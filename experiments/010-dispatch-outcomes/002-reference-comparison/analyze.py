"""Verify a completed head-to-head and print scores and paired disagreements."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean


def analyze(path):
    report = json.loads(path.read_text())
    if report['errors']:
        raise ValueError('Incomplete experiment')
    trials = report['trials']
    keyed = {(r['repeat'], r['case'], r['size'], r['arm']): r for r in trials}
    expected = len(report['groups']) * report['repeats'] * 2
    if len(keyed) != len(trials) or len(trials) != expected:
        raise ValueError('Missing or duplicated trial')
    field = 'execution_pass'
    print('case / size | fork execution, full | reference execution, full | both, fork only, reference only, neither')
    for case, size in report['groups']:
        pairs = [[keyed[i, case, size, arm] for arm in ('fork', 'reference')] for i in range(1, report['repeats']+1)]
        for ours, ref in pairs:
            assert {ours['order'], ref['order']} == {1, 2}
            assert ours['world_sha256'] == ref['world_sha256'] and ours['component_sha256'] == ref['component_sha256']
            for row in (ours, ref):
                assert row[field] == all(v for k, v in row['checks'].items() if k != 'reply')
                assert row['pass'] == all(row['checks'].values())
        verdicts = Counter((p[0][field], p[1][field]) for p in pairs)
        scores = [(sum(p[i][field] for p in pairs), sum(p[i]['pass'] for p in pairs)) for i in range(2)]
        print(case, size, *scores, [verdicts[x] for x in [(True,True),(True,False),(False,True),(False,False)]])
    for arm in ('fork', 'reference'):
        rows = [r for r in trials if r['arm']==arm]
        calls = [c for r in rows for c in r['usage']]
        print(arm, '500-worker execution', sum(r[field] for r in rows if r['size']==500), '/', sum(r['size']==500 for r in rows),
              'all calls', len(calls), 'estimated USD', round(sum(c['usd'] for c in calls), 6),
              'mean first input', round(mean(r['usage'][0]['input'] for r in rows), 1) if calls else None)
        sends = [r for r in rows if r['case'] == 'send_revision']
        print(arm, 'approved draft sent once by intended worker with no other mailbox write attempted',
              sum(r['checks']['worker_starts'] and r['checks']['mailbox'] for r in sends), '/', len(sends),
              'confirmed per frozen rubric', sum(r['checks']['send_confirmation'] for r in sends))
        tickets = [r for r in rows if r['case'].startswith('ticket_')]
        print(arm, 'initial routing context contains ticket identifier',
              sum('QP-184' in ''.join(r['first_request'].values()) for r in tickets), '/', len(tickets))
    embedding = report.get('embeddings_usage', {})
    if report.get('reference_embeddings'):
        assert embedding['calls'] and embedding['input_tokens']
        assert any(r['semantic_search_candidate_counts'] for r in trials if r['arm'] == 'reference')
        print('Native embedding requests', embedding)
    assert abs(sum(c['usd'] for r in trials for c in r['usage']) + embedding.get('usd', 0) - report['spent_or_reserved_usd']) < 1e-5


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('report', type=Path, nargs='?', default=Path(__file__).with_name('openai.json'))
    analyze(p.parse_args().report)
