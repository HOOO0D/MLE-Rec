"""Frozen P7 rehearsal. Scripted transport only; no live mode, model judgement or qualification."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

import study_runner as cli
from acceptance.p13_actions import act
from acceptance.p9_campaign import reply
from mle_rec import actions, cycle_policy, deepseek, egress, learned, live_budget, method_evidence
from mle_rec import paired_cycle, paper_evidence, sources, v15
from mle_rec.schemas import dump, fingerprint, require, write
from mle_rec.skills import digest
from mle_rec.storage import Store
from mle_rec.study_runner import checkpoint, history, read


ROUNDS = {'LIVE-A': 5, 'LIVE-B': 5, 'LIVE-C': 6}
# No sweep or result-dependent choice. Validation arms use the same three C contrasts.
SUBMIT = {'LIVE-A': {1: 'score', 3: 'INIT_STD'}, 'LIVE-B': {1: 1., 3: -1.},
          'LIVE-C': {1: 1., 2: -1., 3: .5}}
BOUNDARIES = ['reserved', 'a_done', 'b_running', 'decided', 'activated']
FIXTURE = dict(query='negative sampling', external_claim='The exponent is selected locally.',
               paper_method='Sampling weights depend on item frequency.',
               paper_conditions='Implicit pairwise ranking uses unseen negatives.',
               parameter_choice='Contrast opposite unit exponents locally to test exposure sensitivity.',
               replication_gap='The paragraph does not specify local smoothing, optimizer or evaluation gates.')


def check_mapping(mapping, text):
    require(type(mapping) is dict and mapping.keys() == FIXTURE.keys() and
            all(type(v) is str and v.strip() == v and 0 < len(v) <= 400 for v in mapping.values()),
            'expected exactly six nonempty mapping strings')
    egress.check_public_reply(mapping)
    sources.query(dict(source=paper_evidence.SOURCE, limit=5, purpose='Check sampling evidence',
                       query=mapping['query']), [paper_evidence.SOURCE])
    require(mapping['paper_method'] != mapping['paper_conditions'], 'method and conditions must differ')
    for field in ('paper_method', 'paper_conditions', 'external_claim'):
        q = mapping[field]
        require(len(q) >= 8 and text.find(q) == text.rfind(q) >= 0, 'missing or ambiguous exact quote')


def papers(unit, fixture_paper, corpus, pin, mapping):
    absent = corpus is pin is mapping is None
    if unit != 'LIVE-B':
        require(absent and not fixture_paper, 'papers only allowed for LIVE-B')
        return None, None, None
    if fixture_paper:
        require(absent, 'cannot mix fixture paper with real inputs')
        snapshot, pin = paper_evidence.fixture()
        fields = FIXTURE.copy()
    else:
        require(corpus and pin and mapping, 'LIVE-B needs --corpus --pin --mapping or explicit --fixture-paper')
        require(corpus.suffix.lower() == '.json' and corpus.stat().st_size <= 70000 and
                mapping.stat().st_size <= 16384, 'invalid snapshot or mapping size')
        snapshot = deepseek._decode(corpus.read_bytes())
        fields = deepseek._decode(mapping.read_bytes())
    data = paper_evidence.open_corpus(snapshot)
    require(pin == snapshot['sha256'] and data['origin'] == ('fixture' if fixture_paper else 'live'),
            'paper origin or pin mismatch')
    check_mapping(fields, data['fragment']['text'])
    return snapshot, fields, data['origin']


def prior_result(view):
    # Only cite actual delivered local outcomes. Never label an abstention as a failed trial.
    items = view['retrieved_memory'].get('experiments', [])
    return next((item for decision in ('FAILED', 'REJECTED', 'PROMOTED') for item in items
                 if item['decision'] == decision and item['applicability'] == 'SAME_SCOPE'), None)


def active_decision(unit, n, view, mapping):
    steps = view['action_evidence']
    used = {x['tool'] for x in steps.values()}
    if unit == 'LIVE-C' and 'skills' not in used:
        return act('skills', 'Check available local advice', dict(query='negative sampling'))
    if n > 1 and 'memory' not in used:
        return act('memory', 'Check rejected and failed prior sampling trials before deciding',
                   dict(query='negative sampling frequency rejected failure'))
    prior = prior_result(view)
    ids = ['EV:champion'] + ([prior['evidence_id']] if prior else [])
    if n > 3:
        if n == 4 and prior and 'history' not in used:
            return act('history', 'Review the earlier outcome before declining another trial',
                       dict(id=prior['evidence_id']), ids)
        ids += [k for k, x in steps.items() if x['tool'] == 'history' and x.get('value')]
        return act('abstain', 'No additional predeclared contrast is supported by the available history.', {}, ids)
    if n in SUBMIT[unit]:
        if 'diagnose' not in used:
            return act('diagnose', 'Inspect parent training and Search subgroups', dict(id='EV:champion'))
        diagnostic = method_evidence.diagnostic(view)
        if not diagnostic:
            return act('abstain', 'The parent diagnosis was unavailable.', {}, ids)
        ids.append(diagnostic)
    if unit == 'LIVE-B':
        if 'search' not in used:
            return act('search', 'Check sampling evidence',
                       dict(query=mapping['query'], source=paper_evidence.SOURCE, limit=5), ids)
        if 'read' in view['tools']:
            hit, = [x for x in view['untrusted_hits'] if x.get('line')]
            return act('read', 'Check the retained paragraph for method details',
                       dict(source_id=hit['source_id'], kind='body', start=hit['line'], count=1), ids)
        if view.get('read_status') != 'OK' or not view.get('external_evidence'):
            return act('abstain', 'No authorized complete paragraph reached this decision.', {}, ids)
        item, = view['external_evidence']
        check_mapping(mapping, item['text'])
        ids.append(item['evidence_id'])
        if n == 2:
            return act('abstain', 'This excerpt does not establish equivalence to local smoothed weights. '
                       'An exact replication is not justified.', {}, ids)
    pair = reply('fixed')
    v15.sampling_plan(pair, list(SUBMIT[unit]).index(n))
    plan = pair[deepseek.PLAN]
    if plan['change'] not in view['legal_changes']:
        return act('abstain', 'Predeclared exponent unavailable under this parent.', {}, ids)
    if mapping:
        plan['hypothesis'].update({k: v for k, v in mapping.items() if k != 'query'})
    if prior:
        plan['novelty_check']['related_experiment_ids'] = [prior['id']]
        if prior['decision'] in ('FAILED', 'REJECTED'):
            plan['novelty_check']['justification'] = 'Avoid repeating the unsuccessful tilt. Isolate a distinct exposure change.'
    plan['hypothesis']['evidence_ids'] = ids
    return act('submit', 'Evaluate the single local contrast', plan, ids)


def decision(unit, role, n, v, mapping):
    op = v['operation']
    if op == learned.OP:
        require((unit, role, n) == ('LIVE-C', 'main', 3), 'out-of-phase induction')
        return cycle_policy.induce(v)
    if op == deepseek.REFLECT:
        result = reply('fixed')[op]
        result.update(OBSERVED_FACT=[int(next(iter(v['evidence_index'])))],
                      INTERPRETATION='Read the measured gate separately from the prediction.',
                      HYPOTHESIS=('Initialization and scoring may affect ranking.' if unit == 'LIVE-A' else
                                  'Training frequency tilt may alter exposure and ranking.'))
        if v.get('may_learn'):
            require((unit, role, n) == ('LIVE-C', 'main', 3), 'unexpected learning permission')
            result['request_skill'] = True
        return result
    if unit == 'LIVE-A':
        require(op == deepseek.PLAN and 'previous_problem' not in v, 'unplanned repair or action')
        if n == 1:
            return reply('generated')[op]
        if n == 3:
            plan = reply('fixed')[op]
            plan['hypothesis'].update(suspected_mechanism='Smaller initialization may reduce noisy early margins.',
                                      proposed_intervention='Set INIT_STD to 0.05 while holding the score fixed.',
                                      assumptions=['Early gradient scale matters for ranking.'])
            plan['novelty_check']['difference_from_prior_attempts'] = 'Change initialization rather than scoring.'
            return plan
        return dict(status='INSUFFICIENT_EVIDENCE', reason='No further justified score intervention in this round.')
    require(op == actions.OP, 'unexpected provider operation')
    return active_decision(unit, n, v, mapping)


class Wire:
    """Inspect the adapter's actual encoded envelope, keeping no raw prompt, response or partition."""
    def __init__(self, unit, batch, mapping=None):
        self.unit, self.mapping = unit, mapping
        self.roles = {live_budget.cache_partition(batch, r): r for r in live_budget.design(unit)['roles']}
        self.rounds, self.counts, self.calls = Counter(), Counter(), []

    def __call__(self, body):
        cfg = deepseek.profile()
        system, user = body['messages']
        role = self.roles[body['user_id']]
        v = json.loads(user['content'])
        op = v['operation']
        require(op in (deepseek.PLAN, deepseek.REFLECT, actions.OP, learned.OP) and
                body == dict(model=cfg['model'], temperature=cfg['sampling']['temperature'],
                             thinking=dict(type=cfg['thinking']), response_format=dict(type=cfg['response_format']),
                             max_tokens=cfg['sampling']['max_tokens'], user_id=body['user_id'], messages=[
                                 dict(role='system', content=deepseek.instruction(op, v)),
                                 dict(role='user', content=deepseek._encode(v))]), 'request fields or settings drift')
        raw = deepseek._encode(body).encode()
        require(len(raw) <= deepseek.BODY_LIMIT and len(raw) + 1024 <= live_budget.INPUT and
                body['max_tokens'] == live_budget.OUTPUT, 'body outside reservation')
        if op == deepseek.PLAN or op == actions.OP and v['step'] == 1:
            self.rounds[role] += 1
        self.counts[role] += 1
        n = self.rounds[role]
        entry = dict(role=role, id=self.counts[role], iteration=n, operation=op, body_fields=sorted(body),
                     body_sha256=sha256(raw).hexdigest(), body_bytes=len(raw),
                     system_bytes=len(system['content'].encode()), context_bytes=len(user['content'].encode()),
                     context_field_bytes={k: len(deepseek._encode(x).encode()) for k, x in v.items()},
                     reserved_input=live_budget.INPUT, reserved_output=live_budget.OUTPUT)
        self.calls.append(entry)
        value = decision(self.unit, role, n, v, self.mapping)
        content = deepseek._encode(value)
        # Synthetic usage for exercising settlement, not tokenizer output or an invoice.
        i, o = (len(raw)+2)//3, (len(content.encode())+2)//3
        entry.update(reply_sha256=digest(value), reply_bytes=len(content.encode()), input_tokens=i, output_tokens=o)
        return dict(model=cfg['model'], id=f'rehearsal-{len(self.calls)}',
                    usage=dict(prompt_tokens=i, completion_tokens=o, total_tokens=i+o),
                    choices=[dict(finish_reason='stop', message=dict(role='assistant', content=content))])

    def reconcile(self, bill):
        require(not bill['blocked'] and bill['live'] is False and bill['actual_cny'] is None and
                bill['calls'] == len(bill['receipts']) == len(self.calls), 'unmatched simulated calls')
        recorded = {(r['role'], r['id']): r for r in bill['receipts']}
        require(len(recorded) == len(self.calls), 'duplicate receipt')
        for event in self.calls:
            receipt = recorded[event['role'], event['id']]
            require(receipt['status'] == 'OK' and receipt['live'] is False and
                    receipt['settlement'] == 'ESTIMATED' and self.roles[receipt['cache_partition']] == event['role']
                    and all(receipt[k] == v for k, v in event.items() if k not in
                            ('body_fields', 'context_field_bytes', 'context_bytes', 'system_bytes', 'reply_bytes')),
                    'body, reply or reservation drift')


def invoke(root, *args):
    out = StringIO()
    with patch.object(sys, 'argv', ['study_runner.py', '--root', str(root), *map(str, args)]), redirect_stdout(out):
        cli.main()
    return out.getvalue().strip()


class Committed(KeyboardInterrupt):
    """Intentional post-commit fault only; never catch a real operator interrupt."""


def exercise(batch, cell, wire):
    folder = batch/'arms'/cell/cell
    run = ('run', cell, '--simulate')
    invoke(batch, *run, '--baseline-only')
    require(not wire.calls and checkpoint(folder)['status'] == 'READY', 'baseline not ready')
    save = Store.save

    def interrupt(store, state, row, action, **details):
        save(store, state, row, action, **details)
        if row and row['iteration'] == 1 and row['phase'] == 'EVALUATION' and row['job'] is None:
            raise Committed

    try:
        with patch.object(Store, 'save', interrupt):
            invoke(batch, *run, '--resume')
    except Committed:
        baseline, prior = history(folder)
    else:
        raise ValueError('post-training interruption not reached')
    trained = prior['attempts'][-1]
    require(trained['stage'] == 'train' and trained['status'] == 'OK' and trained['seed'] == 42 and
            not prior['trials'] and prior['checkpoint_hash'] == fingerprint(Path(prior['checkpoint'])),
            'missing committed first training result')
    recovery = dict(training_sha256=prior['checkpoint_hash'], attempts_sha256=digest(prior['attempts']),
                    proposal_sha256=digest(prior['structured_proposal']), calls=len(wire.calls), boundaries=[])
    output = batch.parent/'recovery.json'
    write(output, dump(recovery))

    def stop(stage):
        if stage in BOUNDARIES and stage not in recovery['boundaries']:
            recovery['boundaries'].append(stage)
            raise Committed

    with patch.object(paired_cycle, 'checkpoint', stop):
        while True:
            try:
                invoke(batch, *run, '--resume')
                break
            except Committed:
                wire.reconcile(live_budget.summary(batch))
                write(output, dump(recovery))
    rows = history(folder)
    current = rows[1]
    require(rows[0] == baseline and all(prior[k] == current.get(k) for k in
            ('structured_proposal', 'git_commit', 'submission') if k in prior) and
            all(current[k][:len(prior[k])] == prior[k] for k in ('attempts', 'llm_calls')) and
            current['trials'] and current['trials'][0]['checkpoint_hash'] == prior['checkpoint_hash'],
            'resumed without the committed prefix')
    return recovery


def audit_rows(unit, role, folder, expected):
    state, rows = checkpoint(folder), history(folder)
    seeds = [42, 43, 44] if role == 'main' else [1042, 1043]
    require(state['status'] == 'COMPLETED' and state['iterations'] == expected == len(rows)-1 and
            state['study']['comparison']['role'] == role, 'unexpected campaign status or length')
    results = []
    for n, row in enumerate(rows):
        jobs = [(j['stage'], j['seed']) for j in row['attempts']]
        trials = [t['seed'] for t in row['trials']]
        require(row['iteration'] == n and row['random_seeds'] == seeds and row['phase'] == 'COMPLETED' and
                len(jobs) == len(set(jobs)) and all(j['status'] == 'OK' for j in row['attempts']) and
                trials == [s for stage, s in jobs if stage == 'train'] == [s for stage, s in jobs if stage == 'evaluate']
                and trials == seeds[:len(trials)], 'unexpected or duplicate worker jobs')
        steps = row.get('actions', [])
        names = [s['name'] for s in steps]
        proposal = n in SUBMIT[unit]
        if n == 0:
            require(trials == seeds and not names and not row.get('llm_calls'), 'invalid baseline')
        elif proposal:
            require(trials and row.get('structured_reflection') and row['promotion_status'] in ('REJECTED','PROMOTED'),
                    'missing measured candidate')
            if unit == 'LIVE-A':
                require(not names and row['change']['variable'] == SUBMIT[unit][n] and row['score_witnesses'],
                        'score or numeric contrast missing')
            else:
                require(names.count('submit') == 1 and names[-1] == 'submit' and row.get('submission') and
                        row['method']['exponent'] == SUBMIT[unit][n] and row['sampling_witnesses'][str(seeds[0])]['changed'] > 0
                        and (unit != 'LIVE-B' or row['source_link']['evidence_id'] in steps[-1]['cited']),
                        'missing sampler intervention or citation')
        else:
            require(not jobs and not row.get('git_commit') and row.get('proposal_status') == 'INSUFFICIENT_EVIDENCE',
                    'abstention executed')
        cited = []
        if n and unit != 'LIVE-A':
            require(steps[-1]['status'] == ('SUBMITTED' if proposal else 'ABSTAINED') and
                    all(x['status'] in ('OK','EMPTY') and not x['requests'] for x in steps[:-1]), 'invalid tool trace')
            if unit == 'LIVE-B' and n == 2:
                require('read' in names and row['literature']['visible'][0] in steps[-1]['cited'],
                        'missing evidence-based abstention')
            if role == 'main':
                cited = row['research_trace']['cited_experiments']
                if n in (3, 4):
                    require('memory' in names and cited, 'missing historical citation')
        results.append(dict(iteration=n, actions=names, decision=row['promotion_status'], failure=row.get('failure_type'),
                            trials=trials, confirmation=len(row['confirmation']), jobs=len(jobs),
                            cited_iterations=[int(x.rsplit('-', 1)[1]) for x in cited],
                            gates={k: v['status'] for k, v in row['verification'].items()}))
    return results


def run(unit, root, public, *, corpus=None, pin=None, mapping=None, fixture_paper=False):
    root, public = root.absolute(), public.absolute()
    require(root.resolve() == root and not root.exists() and not root.is_relative_to(public.resolve()),
            'need a fresh separate output root')
    snapshot, fields, origin = papers(unit, fixture_paper, corpus, pin, mapping)
    root.mkdir(parents=True, exist_ok=False)
    batch, cell = root/'batch', unit+'_17'
    extra = []
    if snapshot:
        if fixture_paper:
            corpus = root/'fixture-paper.json'
            write(corpus, dump(snapshot))
        extra = ['--corpus', corpus.absolute(), '--corpus-sha256', snapshot['sha256']]
    invoke(batch, 'freeze', public/'task.yaml', '--commitment', public/'commitment.json', '--protocol', 'p201-b',
           '--unit', unit, '--simulate', *extra)
    spec = read(batch/'batch.json')
    rt = spec['runtime']
    require(spec['live'] is rt['live'] is False and rt['rehearsal'] == 'p201-b' and rt['unit'] == unit and
            rt['paper_origin'] == origin and spec['task']['dataset_name'] == 'MovieLens-100K' and
            spec['task']['training_config']['device'] == 'cpu', 'unexpected rehearsal contract')
    wire = Wire(unit, digest(spec), fields)
    accounting = dict(unit=unit, dataset=spec['task']['dataset_name'], paper_origin=origin,
                      paper_pin=snapshot and snapshot['sha256'], mapping_sha256=fields and digest(fields),
                      model_transport='simulated', model_http_requests=0, provider=deepseek.profile(),
                      usage_basis='synthetic ceil(UTF-8 bytes / 3) of request and compact reply; not actual tokens',
                      batch=digest(spec), planned=SUBMIT[unit])
    try:
        with deepseek.simulated(wire):
            recovery = exercise(batch, cell, wire)
            seal = invoke(batch, 'seal')
            invoke(batch, 'report', '--output', root/'report')
            try:
                invoke(batch, 'run', cell, '--simulate', '--resume')
            except ValueError as exc:
                require('sealed' in str(exc).lower(), 'unexpected post-seal error')
            else:
                raise ValueError('sealed resume accepted')
        data = read(root/'report'/'development.json')
        report, = data['campaigns']
        bill = report['budget']
        wire.reconcile(bill)
        decision = report.get('study_decision')
        roles = {'main': ROUNDS[unit]}
        if unit == 'LIVE-C':
            require(decision in ('REJECTED', 'VALIDATED', 'INCONCLUSIVE', 'NO_CANDIDATE') and
                    len(report['followup']) == 3, 'missing validation outcome')
            if decision != 'NO_CANDIDATE':
                roles.update(A=3, B=3)
                require(recovery['boundaries'] == BOUNDARIES and report['validation_phase'] == 'PUBLISHED',
                        'missing validation recovery')
        require(seal == data['seal'] and data['batch'] == digest(spec) and roles == wire.rounds and
                roles.keys() == bill['roles'].keys() and report['total']['llm_calls'] == bill['calls'] and
                (unit == 'LIVE-A' or len(report['research_trace']) == roles['main']), 'report drift')
        results = {}
        for db in batch.rglob('harness.sqlite3'):
            role = checkpoint(db.parent)['study']['comparison']['role']
            results[role] = audit_rows(unit, role, db.parent, roles[role])
        require(results.keys() == roles.keys(), 'missing campaign archive')
        accounting.update(seal=seal, sealed_resume_denied=True, recovery=recovery, results=results,
                          study_decision=decision, validation_phase=report.get('validation_phase'),
                          budget={k: v for k, v in bill.items() if k != 'receipts'},
                          total_body_bytes=sum(x['body_bytes'] for x in wire.calls),
                          max_body_bytes=max(x['body_bytes'] for x in wire.calls), reconciled=True)
    finally:
        folder = batch/'arms'/cell/cell
        write(root/'bodies.json', dump(wire.calls))
        if (folder/'harness.sqlite3').exists():
            state = checkpoint(folder)
            accounting.update({k: state[k] for k in ('status', 'reason', 'iterations')})
        write(root/'accounting.json', dump(accounting))
    print(unit, accounting['status'], decision, len(wire.calls), seal, flush=True)


def main():
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('unit', choices=ROUNDS)
    parser.add_argument('root', type=Path)
    parser.add_argument('--public', required=True, type=Path)
    parser.add_argument('--corpus', type=Path)
    parser.add_argument('--pin')
    parser.add_argument('--mapping', type=Path)
    parser.add_argument('--fixture-paper', action='store_true')
    run(**vars(parser.parse_args()))


if __name__ == '__main__':
    main()
