"""Offline, batch-specific audit of P20.1-D4. Never run or resume a campaign."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from statistics import fmean
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'runs/f4-d699ea36c1'
BATCH = 'cf3d453c7647217c2e834bd98f30924cbb4fa03061f486add970931f1f356e0d'
CODE = 'd699ea36c1baf7566aed2489163bb3fceda75d713435b8bb381dea9b27411ed9'
LAUNCH = '059a5bfa0009c24a33e582feb71faa3f5902a72b70fddc84f8c02b1a421b671e'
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
    assert stamp['stage'] == 'P20.1-D4' and stamp['batch'] == BATCH and stamp['candidate'] == CODE
    return live_budget.summary(C)


sys.path.insert(0, str(ROOT / 'ops/p201c'))
from d3_audit import action_context, measure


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
            rec.update(directory=view["history_directory"], action=step.get('name'), result=step['status'], choices=[v['value'] for v in view['legal_changes']],
                       memory=[x['id'] for x in view['retrieved_memory'].get('experiments', [])],
                       skills=len(view['active_skills']), cited=step.get('cited', []))
        elif op == learned.OP:
            rec['input_iterations'] = sorted(v['fact']['iteration'] for v in view['experiments'].values())
        else:
            assert ('"skill_decision"' in deepseek.instruction(op, view)) == view.get('may_learn', False)
            info = view['feedback']
            assert info["current"]["experiment"] == row["experiment_id"]
            assert info["original"] == live_cycle.claim(row)
            rec.update(feedback_hash=digest(info), prior=[f['experiment'] for f in info['prior']],
                       paired=info['current']['complete'], search_pass=info['current']['search_threshold_met'],
                       may_learn=view.get('may_learn', False), evidence=view['evidence_index'],
                       diagnostic_count=len(view['evaluation_diagnostics']),
                       recent=len(view['recent_experiments']), retrieved=bool(view['retrieved_memory']))
        result.append(rec)
    return result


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
                # Reuse the read-only snapshot. Store(folder) can initialize SQLite on open.
                with patch.object(runner, 'history', return_value=rows):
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
    return role, dict(status=state['status'], champion=state['champion'], active=state['active'],
                      archived=len(done), rounds=results)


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
                  wall_seconds=bill['roles']['main']['wall_seconds'] if (C/'sealed.json').exists() else None,
                  sent=sum(bool(c['sent']) for c in receipts))
    result = dict(batch=BATCH, source=CODE, launcher=LAUNCH, totals=totals, branches=branches,
                  receipts_sha256=digest(receipts), sealed=False)
    if not (C/'sealed.json').exists():
        from mle_rec.schemas import fingerprint
        folder = C / 'arms/LIVE-C_17'
        assert fingerprint(folder / 'knowledge.sqlite3') == '392d0aa9032b72453ec7a0a6d77112a93e2f80d61d591d751a2198536ff83990'
        assert fingerprint(folder / 'LIVE-C_17/harness.sqlite3') == '356319d57c0c6d3e212531026e565ba2dd0a540996ae3fa5a7a50d3936952df1'
        assert len(receipts) == totals['sent'] == 6 and not totals['reserved_calls']
        assert all(c['status'] == 'OK' and c['settlement'] == 'ESTIMATED' for c in receipts)
        assert branches['main']['rounds'][-1]['phase'] == 'VERIFICATION'
        result.update(outcome=dict(interrupted=True, induction='BOUNDARY_NOT_REACHED',
                                   wall_expired=bill['roles']['main']['remaining']['wall_seconds'] < 0))
    if (C/'sealed.json').exists():
        seal = digest(runner.read(C/'sealed.json'))
        summary, = v15_report.development(C, seal)['campaigns']
        from mle_rec.schemas import fingerprint
        report_hash = fingerprint(BASE/'report/development.json')
        original, = runner.read(BASE/'report/development.json')['campaigns']
        assert not bill['blocked'] and totals['calls'] == totals['sent'] <= 73
        assert all(c['status'] == 'OK' and c['finish_reason'] == 'stop' and c['http_status'] == 200
                   and c['settlement'] == 'ESTIMATED' for c in receipts)
        assert sum(len(r["calls"]) for arm in branches.values() for r in arm["rounds"]) == totals["calls"]
        assert summary['induction_decision'] == branches['main']['rounds'][3]['reflection']['skill_decision']
        result.update(sealed=True, seal=seal, report_sha256=report_hash, outcome={k:summary[k] for k in (
            'validation_phase','study_decision','validation_reason','followup','stop_reason','induction','induction_decision',
            'skill_opportunities','validation_comparison')})
        assert all(original[k] == v for k, v in result['outcome'].items())
    return result


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, ensure_ascii=True, sort_keys=True, allow_nan=False))
