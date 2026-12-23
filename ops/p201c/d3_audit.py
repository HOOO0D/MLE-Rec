"""Offline, batch-specific audit of P20.1-D3. Never run or resume a campaign."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
from statistics import fmean
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'runs/d3-8664366f52'
BATCH = 'd4b95374cb9f6362b50f5d1a15e98d0868ce2ca92b415dbb4f60a9983f953cab'
CODE = '8664366f523d94b1a0ade5baa788675d854644d4cf452d7b61bab452cc1af33f'
LAUNCH = '3d38f0f6bfcbe5bc2529beb421217af36bded4fbe6e2cbf4c66541965ec9b0e7'
C = BASE / 'C'


def setup():
    if not __debug__ or not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise RuntimeError('use -I -B -S with assertions')
    sys.path.insert(0, str(ROOT / 'ops/p201c'))
    import c2_baseline, live_a
    sys.addaudithook(c2_baseline.offline)
    live_a.pinned(BASE / 'launch.py', LAUNCH)
    live_a.SOURCE, live_a.CANDIDATE = BASE / 'source', CODE
    os.chdir(live_a.SOURCE)
    sys.path.append(str(Path(sys.executable).parent / 'Lib/site-packages'))
    live_a.verify_source()
    sys.path[:0] = [str(live_a.SOURCE / 'src'), str(live_a.SOURCE)]
    from mle_rec import study_runner as runner, live_budget
    from mle_rec.skills import digest
    assert runner.ROOT == live_a.SOURCE and digest(runner.read(C/'batch.json')) == BATCH
    spec, _ = runner.load(C)
    assert digest(spec) == BATCH and spec['live'] and spec['runtime']['unit'] == 'LIVE-C'
    stamp = runner.read(BASE/'start.used')
    assert stamp['stage'] == 'P20.1-D3' and stamp['batch'] == BATCH and stamp['candidate'] == CODE
    return live_budget.summary(C)


def action_context(folder, state, r, i):
    from mle_rec import actions, study_runner as runner
    from mle_rec.skills import digest
    final = r.get('action_view') or runner.read(folder / r['experiment_id'] / 'research_context_actions.json')
    steps = r['actions']
    step = steps[i]
    ctx = deepcopy(final)
    ctx.update(step=i+1, remaining_budget=step['remaining'])
    ctx['action_evidence'] = {k: v for k, v in final['action_evidence'].items() if k in step['visible']}
    ctx.pop('last_observation', None)
    if i:
        prev = steps[i-1]
        ctx['last_observation'] = dict(name=prev['name'], status=prev['status'])
        if prev['status'] != 'CLIPPED':
            ctx['last_observation']['evidence_id'] = 'EV:action:' + prev['id']
    if not any(s['name'] == 'skills' for s in steps[:i]):
        ctx['active_skills'] = []
    if not any(s['name'] == 'memory' for s in steps[:i]):
        ctx['retrieved_memory'] = {}
    elif ctx.get('retrieved_memory', {}).get('experiments'):
        ctx['retrieved_memory']['experiments'] = [e for e in ctx['retrieved_memory']['experiments']
                                                   if e['evidence_id'] in step['visible']]
    ctx['tools'] = actions.menu(state, ctx, step['remaining'])
    assert sorted(ctx['tools']) == step['available']
    assert digest(ctx) == step['input'] and actions.size(ctx) == step['input_bytes']
    return ctx


def wire(folder, state, row, task, memory):
    from mle_rec import actions, deepseek, learned, live_cycle, study_runner as runner
    from mle_rec.skills import digest
    result = []
    for i, call in enumerate(row.get('llm_calls', [])):
        op = call['operation']
        if op == actions.OP:
            ctx = action_context(folder, state, row, i)
        elif op == 'reflect_enhanced':
            ctx = runner.read(folder / row['experiment_id'] / f'reflection_context_{i}.json')
        else:
            assert op == learned.OP and row['iteration'] == 3
            ctx = learned.evidence(memory, task, state, 3)
            assert digest(ctx) == row['learned_context_sha256']
        view = live_cycle._wire(state['study']['comparison'], call, ctx)
        rec = {k: call.get(k) for k in ('id','stage','body_sha256','body_bytes','status','failure_code',
            'http_status','finish_reason','settlement','input_tokens','output_tokens','cache_hit_tokens',
            'cache_miss_tokens','estimated_cny','band','latency_ms','model','reported_model','sent')}
        if op == actions.OP:
            step = row['actions'][i]
            rec.update(action=step.get('name'), result=step['status'], choices=[v['value'] for v in view['legal_changes']],
                       memory=[x['id'] for x in view['retrieved_memory'].get('experiments', [])],
                       skills=len(view['active_skills']), cited=step.get('cited', []))
        elif op == learned.OP:
            rec['input_iterations'] = sorted(v['fact']['iteration'] for v in view['experiments'].values())
        else:
            assert ('"request_skill":true' in deepseek.instruction(op, view)) == view.get('may_learn', False)
            rec.update(may_learn=view.get('may_learn', False), evidence=view['evidence_index'],
                       diagnostic_count=len(view['evaluation_diagnostics']),
                       recent=len(view['recent_experiments']), retrieved=bool(view['retrieved_memory']))
        result.append(rec)
    return result


def measure(folder, state, row):
    from mle_rec import observations, sampling
    from mle_rec.schemas import fingerprint
    observations.verify(folder, state, row)
    src = Path(row['source'])
    assert folder in src.resolve().parents and src.resolve() == src
    sampling.verify_method(src, row['method'], row['method_sha256'])
    if row['iteration']:
        assert row['structured_proposal']['change'] == row['change']
        assert row['change']['value'] == row['method']['exponent']
    seeds = {}
    for trial in row['trials']:
        k = str(trial['seed'])
        diag = row['diagnostics'][k]
        for stage, field in [('train', 'train_artifact'), ('evaluate', 'eval_artifact')]:
            job, = [a for a in row['attempts'] if a['stage'] == stage and a['seed'] == trial['seed']]
            p = (folder / diag[field]).with_name('output.json')
            assert p.resolve() == p and p.parent == Path(job['directory']) and job['status'] == 'OK'
            assert fingerprint(p) == job['output_sha256']
            out = json.loads(p.read_bytes())
            assert out['method_sha256'] == row['method_sha256'] == job['method_sha256']
            if stage == 'train':
                assert out['sampling_witness'] == row['sampling_witnesses'][k]
            else:
                assert out['metrics'] == trial['metrics']
        groups = diag['evaluation_diagnostics']['groups']
        seeds[k] = dict(trial['metrics'], frequency=row['sampling_witnesses'][k]['mean_train_frequency'],
                        gradient_mean=diag['gradient_statistics']['global_gradient_l2_norm'],
                        head=groups['head']['recall'], tail=groups['tail']['recall'])
    return dict(per_seed=seeds, means={k:fmean(x[k] for x in seeds.values()) for k in next(iter(seeds.values()))})


def branch(path):
    from mle_rec import live_budget, research_trace, live_cycle, memory, study_runner as runner
    from mle_rec.schemas import TaskSpec
    from mle_rec.skills import digest
    folder = path.parent
    state, rows = live_budget._read(path)
    task = TaskSpec(**runner.read(folder/'task.resolved.json'))
    role = state['study']['comparison']['role']
    archive = folder.parent/'knowledge.sqlite3'
    assert archive.resolve() == archive and archive.is_file()
    with closing(sqlite3.connect(':memory:', uri=True)) as db:
        db.execute('ATTACH DATABASE ? AS mem', (archive.as_uri() + '?mode=ro',))
        db.execute('PRAGMA query_only=ON')
        from mle_rec import learned, skills
        mem = SimpleNamespace(db=db, base=folder.parent, skills=skills.SkillLibrary(db))
        mem.episode = lambda eid: memory.Memory.episode(mem, eid)
        done = [r for r in rows if r['phase'] == 'COMPLETED']
        if role == 'main':
            research_trace.verify(db, task, state, done)
        else:
            live_cycle.check_archive(db, task, state, rows, dict(scope=memory.scope_of(task, state)))
        results = []
        for r in rows:
            item = dict(iteration=r['iteration'], phase=r['phase'], parent=r['parent_iteration'],
                        decision=r['promotion_status'], failure=r.get('failure_type'),
                        exponent=(r.get('method') or {}).get('exponent'), seeds=r['random_seeds'],
                        gates={k:v['status'] for k,v in r['verification'].items()},
                        failed_checks={k:v['failed_checks'] for k,v in r['verification'].items() if v['failed_checks']},
                        calls=wire(folder, state, r, task, mem))
            if r['phase'] == 'COMPLETED':
                live_cycle.check_views(folder, state, r)
            if r['trials']:
                item.update(measure(folder, state, r))
                if r['iteration']:
                    scores = results[r['parent_iteration']]['per_seed']
                    ds = {k: v['NDCG@10'] - scores[k]['NDCG@10'] for k, v in item['per_seed'].items()}
                    item.update(ndcg_delta=ds, mean_delta=fmean(ds.values()), wins=sum(x>0 for x in ds.values()))
            if r.get('structured_proposal'):
                proposal = r['structured_proposal']
                item.update(hypothesis=proposal['hypothesis'], novelty=proposal['novelty_check'],
                            skills_used=r['skills_used'])
            if r.get('structured_reflection'):
                item['reflection'] = r['structured_reflection']
            if r.get('learned_output') is not None:
                item['candidate'] = r['learned_output']['method']
            if r.get('distillation_skip'):
                item['distillation_skip'] = r['distillation_skip']
            if 'research_trace' in r:
                trace = r['research_trace']
                item.update(cited_experiments=trace['cited_experiments'], skills=trace['skills'])
            if role == 'main' and r['iteration'] == 3 and r.get('structured_reflection'):
                evidence = learned.evidence(mem, task, state, 3)
                item['offline_compatibility'] = dict(eligible=learned.compatible(evidence),
                    prior=[v['fact']['iteration'] for v in evidence['experiments'].values()])
            results.append(item)
    return role, dict(status=state['status'], champion=state['champion'], archived=len(done), rounds=results)


def report():
    bill = setup()
    from mle_rec import study_runner as runner, v15_report
    from mle_rec.skills import digest
    branches = dict(branch(p) for p in sorted(C.rglob('harness.sqlite3')))
    assert branches.keys() == bill['roles'].keys()
    totals = {k: bill[k] for k in ('calls','known_tokens','guarded_cny','estimated_cny','unknown',
                                  'overrun','reserved_calls','blocked','global_cny')}
    receipts = bill['receipts']
    totals.update({k:sum(c[k] or 0 for c in receipts) for k in
                   ('input_tokens','output_tokens','cache_hit_tokens','cache_miss_tokens')})
    totals.update(cpu_seconds=sum(r['cpu_seconds'] for r in bill['roles'].values()),
                  wall_seconds=bill['roles']['main']['wall_seconds'],
                  sent=sum(bool(c['sent']) for c in receipts))
    result = dict(batch=BATCH, source=CODE, launcher=LAUNCH, totals=totals, branches=branches,
                  receipts_sha256=digest(receipts), sealed=False)
    if (C/'sealed.json').exists():
        seal = digest(runner.read(C/'sealed.json'))
        summary, = v15_report.development(C, seal)['campaigns']
        from mle_rec.schemas import fingerprint
        assert seal == '522300606dd1b71abfde5fb316b8b3a6cde22cef4020dc23496004a8a19f0a6c'
        report_hash = fingerprint(BASE/'report/development.json')
        assert report_hash == '969b75afdc229bc81837e068fca416b6675db56a75ada14e33f8cf22a3c48dd7'
        original, = runner.read(BASE/'report/development.json')['campaigns']
        assert not bill['blocked'] and totals['calls'] == totals['sent'] == 12
        assert all(c['status'] == 'OK' and c['finish_reason'] == 'stop' and c['http_status'] == 200
                   and c['settlement'] == 'ESTIMATED' for c in receipts)
        assert set(branches) == {'main'} and branches['main']['archived'] == 4
        rounds = branches['main']['rounds']
        assert len(rounds) == 4 and all(sorted(r['per_seed']) == ['42','43','44'] for r in rounds)
        assert [r['calls'][-1]['may_learn'] for r in rounds[1:]] == [False, False, True]
        assert rounds[3]['offline_compatibility']['eligible'] and 'request_skill' not in rounds[3]['reflection']
        assert summary['induction'] == 'NOT_REQUESTED' and summary['study_decision'] == 'NO_CANDIDATE'
        result.update(sealed=True, seal=seal, report_sha256=report_hash, outcome={k:summary[k] for k in (
            'validation_phase','study_decision','validation_reason','followup','stop_reason','induction',
            'skill_opportunities','validation_comparison')})
        assert all(original[k] == v for k, v in result['outcome'].items())
    return result


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, ensure_ascii=True, sort_keys=True, allow_nan=False))
