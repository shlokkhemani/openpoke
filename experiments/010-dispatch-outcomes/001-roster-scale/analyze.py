"""Verify the paired data and summarize worker starts, execution and reply scores."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from roster_scale import cases, verified_pairs


def verdicts(rows, flag):
    if flag == 'starts':
        return [row['checks']['worker_starts'] for row in rows]
    return [row[flag] for row in rows]


def pair_counts(pairs, flag):
    counts = Counter(tuple(verdicts(pair, flag)) for pair in pairs)
    return [counts[key] for key in [(True, True), (True, False), (False, True), (False, False)]]


def summarize(group, pairs):
    for size_index, size in enumerate((10, 500)):
        rows = [p[size_index] for p in pairs]
        calls = [u for r in rows for u in r['usage']]
        stats = {k: sum(verdicts(rows, k)) for k in ('starts', 'execution_pass', 'pass')}
        stats.update(trials=len(rows), model_calls=len(calls), input_tokens=sum(u['input'] for u in calls),
                     first_call_mean_input=round(mean(r['usage'][0]['input'] for r in rows), 1) if calls else None,
                     search_turns=sum(any('search_worker_history' in step for step in r['router_choices']) for r in rows),
                     estimated_usd=round(sum(u['usd'] for u in calls), 5))
        print(group, size, json.dumps(stats))
    for flag in ('starts', 'execution_pass', 'pass'):
        print(f'{group} {flag} [both pass, 10 only, 500 only, neither]', pair_counts(pairs, flag))


def main(path):
    report = json.loads(path.read_text())
    pairs = verified_pairs(report)
    case_map = {case['case']: case for case in cases()}
    for small, large in pairs:
        for row in (small, large):
            assert row['pass'] == all(row['checks'].values())
            assert row['execution_pass'] == all(v for k, v in row['checks'].items() if k != 'reply')
            if report['settings']['model'] != 'scripted':
                assert row['usage']
    ordinary = [p for p in pairs if not case_map[p[0]['case']].get('challenge')]
    challenge = [p for p in pairs if case_map[p[0]['case']].get('challenge')]
    summarize('Primary', ordinary)
    summarize('Challenge', challenge)
    print('Case | exact starts (10, 500) | execution (10, 500) | full rubric (10, 500)')
    for name in case_map:
        group = [p for p in pairs if p[0]['case'] == name]
        columns = [tuple(sum(verdicts([p[i] for p in group], flag)) for i in range(2))
                   for flag in ('starts', 'execution_pass', 'pass')]
        print(name, *columns, sep=' | ')
    for small, large in pairs:
        for row in (small, large):
            if not row['pass']:
                failed = [k for k, ok in row['checks'].items() if not ok]
                print('Miss', row['repeat'], row['size'], row['case'], failed, row['starts'], row['replies'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path, nargs='?', default=HERE / 'openai.json')
    main(parser.parse_args().report)
