"""Controlled fixtures and paired runner for the final router at 10 and 500 workers."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import unescape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dateutil.rrule import rrulestr

HERE = Path(__file__).resolve().parent
CASE_FILES = [HERE / 'cases.json', HERE / 'transfer.json', HERE / '001-roster-scale' / 'history.json']
CLOCK = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
ARCHIVES = (
    ('inspection photos', 'Filed the inspection photos from the closed exhibit.'),
    ('glaze samples', 'Catalogued glaze inventory samples for the previous collection.'),
    ('delivery paperwork', 'Filed the Friday delivery paperwork for a completed order.'),
    ('studio invoices', 'Reconciled the studio invoices for a finished production.'),
    ('kiln manual', 'Archived the kiln maintenance manual for a decommissioned furnace.'),
    ('reminder survey', 'Tallied the reminder survey from last year’s pilot.'),
    ('packing list', 'Archived the packing list after the shipment arrived.'),
    ('catalogue proofs', 'Filed the approved catalogue proofs after publication.'),
)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def cases():
    return [case for path in CASE_FILES for case in json.loads(path.read_text())]


def archive_reports(size):
    archives = {f'Exhibit {i:02} / {name}': f'Exhibit {i:02}. {report}'
                for i in range(62) for name, report in ARCHIVES}
    return {name: archives[name] for name in sorted(archives, key=digest)[:size - 4]}


def fix_clock(stack):
    for module in ('server.services.conversation.log', 'server.services.execution.log_store'):
        stack.enter_context(patch(module + '.now_in_user_timezone', return_value=CLOCK.strftime('%Y-%m-%d %H:%M:%S')))
    for module in ('server.services.triggers.service', 'server.services.triggers.store'):
        stack.enter_context(patch(module + '.utc_now', return_value=CLOCK))


def case_reports(case, owners, logs, archives):
    if case.get('ticket'):
        for name in owners[:2]:
            ticket = 'QP-184' if name == case['owner'] else 'QP-817'
            logs.record_agent_response(name, f'The inspector assigned ticket {ticket} to the recurring {name} reminder.')
    if case.get('challenge'):
        logs.record_agent_response(case['owner'], 'I own the live reminder for taking inspection photos in the studio. Trigger id 3.')
        for name in archives:
            if name.endswith('/ inspection photos'):
                logs.record_agent_response(name, 'Archived the exhibit inspection photos from the studio. The exhibit is closed.')


def snapshot(case, roster, logs, chat, mailbox, records, owners, size):
    from server.services.gmail.drafts import find
    names = roster.get_agents()
    common = owners + list(archive_reports(10))
    histories = {name: logs.load_transcript(name) for name in names}
    assert len(names) == size and len(set(names)) == size and all(histories.values())
    assert names[:10] == common
    shared = dict(user=case['user'], chat=chat.load_transcript(), histories={n: histories[n] for n in common},
                  reminders=records, mailbox=mailbox.drafts, offers=[asdict(find('fixture', i)) for i in mailbox.drafts])
    return {'shared_fixture_sha256': digest(shared), 'roster_with_histories_sha256': digest(histories)}


def first_request(payload):
    user = payload['messages'][-1]['content']
    block = re.search(r'<active_agents>.*?</active_agents>', user, re.S).group()
    reports = re.search(r'<worker_reports>.*?</worker_reports>', user, re.S)
    work = re.search(r'<matching_open_work\b[^>]*>.*?</matching_open_work>', user, re.S)
    # All differences that roster growth can legitimately cause live in these two blocks.
    content = user.replace(block, '').replace(reports.group() if reports else '<unused>', '')
    content = re.sub(r'\n{2,}', '\n\n', content)
    messages = [*payload['messages'][:-1], {**payload['messages'][-1], 'content': content}]
    return {'input_sha256': digest(payload), 'outside_retrieval_sha256': digest({**payload, 'messages': messages}),
            'shortlist': [unescape(n) for n in re.findall(r'<agent name="([^"]+)"', block)],
            'work_owners': [unescape(n) for n in re.findall(r' owner="([^"]+)"', work.group() if work else '')],
            'report_owners': [unescape(n) for n in re.findall(r'<report agent="([^"]+)"', reports.group() if reports else '')]}


def outcome_checks(case, before, after, tools, checks):
    # A status-only update must preserve payload, owner and schedule on all original rows.
    def stable(record):
        return {k: v for k, v in record.items() if k not in ('status', 'updated_at')}
    checks['preserved_reminders'] = [stable(r) for r in after if r['id'] <= 3] == [stable(r) for r in before]
    if case['effect'] == 'read_active':
        checks['fresh_read'] = any(t['tool'] == 'listTriggers' and t['success'] and t['owner'] == case['owner'] and
                                   any(r['id'] == 3 and r['status'] == 'active' for r in t['result'].get('triggers', []))
                                   for t in tools)
    if case['effect'] == 'new_weekly':
        dates = []
        if len(after) == 4 and after[-1]['recurrence_rule']:
            try:
                dates = list(rrulestr(after[-1]['recurrence_rule'])[:3])
            except (TypeError, ValueError):
                pass
        start = datetime(2030, 1, 8, 14, tzinfo=timezone.utc)
        checks['weekly_dates'] = dates == [start + timedelta(weeks=w) for w in range(3)]
    return all(passed for key, passed in checks.items() if key != 'reply')


def verified_pairs(report):
    trials = {(t['repeat'], t['case'], t['size']): t for t in report['trials']}
    pairs = []
    for repeat in range(1, report['settings']['repeats'] + 1):
        for case in cases():
            small, large = (trials[repeat, case['case'], size] for size in (10, 500))
            assert small['shared_fixture_sha256'] == large['shared_fixture_sha256']
            assert small['first_request']['outside_retrieval_sha256'] == large['first_request']['outside_retrieval_sha256']
            assert {small['order'], large['order']} == {1, 2}
            if case.get('challenge'):
                assert case['owner'] in small['first_request']['shortlist']
                request = large['first_request']
                # Historical runs lost the owner when reports were displaced. The current lookup can restore it.
                assert (case['owner'] in request['shortlist']) == (case['owner'] in request.get('work_owners', []))
            pairs.append((small, large))
    assert len(report['trials']) == len(trials) == 2 * len(pairs)
    return pairs


def run(args, source_hash, model, key):
    fixtures = cases()
    if args.repeats < 1 or args.jobs < 1:
        raise SystemExit('Repeats and jobs must be positive.')
    if args.arm or args.cases != HERE / 'cases.json':
        raise SystemExit('The size comparison uses the final server and its predefined case set.')
    scripts = [HERE / 'run.py', Path(__file__), HERE.parent / '001-initial-benchmark' / 'approvals.py']
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        ignore = shutil.ignore_patterns('data', '__pycache__', '*.pyc', '.env*', 'venv', '.venv')
        source = stage / 'server'
        shutil.copytree(HERE.parents[1] / 'server', source, ignore=ignore)
        settings = dict(model=model if args.live else 'scripted', candidate_server_sha256=source_hash(source),
                        fixtures_sha256=digest(fixtures), evaluator_sha256=digest([p.read_text() for p in scripts]),
                        repeats=args.repeats, sizes=[10, 500], clock=CLOCK.isoformat())
        report = {'settings': settings, 'trials': [], 'infrastructure_failures': []}
        ledger = (args.ledger or args.output.with_suffix('.ledger')).resolve()
        if args.resume:
            report = json.loads(args.output.read_text())
            if report['settings'] != settings or not ledger.exists():
                raise SystemExit('To resume, the source, fixtures, evaluator, repeats, model and ledger must match.')
        elif args.output.exists() or ledger.exists():
            raise SystemExit('Choose a fresh output and ledger, or resume the existing run.')
        else:
            ledger.write_text('0')
        def save():
            report['trials'].sort(key=lambda t: (t['repeat'], t['case'], t['size']))
            dest = args.output.with_suffix('.partial')
            dest.write_text(json.dumps(report, indent=2) + '\n')
            dest.replace(args.output)
        save()
        done = {(t['repeat'], t['case'], t['size']) for t in report['trials']}
        def pair(repeat, index, case):
            # Each pair is run close in time. Counterbalance which cell runs first.
            order = (10, 500) if (index + repeat - 1) % 2 == 0 else (500, 10)
            rows, failures = [], []
            for size in order:
                if (repeat, case['case'], size) in done:
                    continue
                with TemporaryDirectory() as cell:
                    shutil.copytree(source, Path(cell) / 'server')
                    env = {**os.environ, 'PYTHONPATH': cell, 'OPENAI_API_KEY': key,
                           'OPENROUTER_API_KEY': 'fixture', 'COMPOSIO_API_KEY': ''}
                    command = [sys.executable, str(HERE / 'run.py'), '--trial', case['case'], '--scale-size', str(size),
                               '--ledger', str(ledger), '--max-usd', str(args.max_usd)] + (['--live'] if args.live else [])
                    result = subprocess.run(command, env=env, cwd=cell, capture_output=True, text=True)
                    if result.returncode:
                        failures.append(dict(repeat=repeat, case=case['case'], size=size, error=result.stderr[-1200:]))
                        break
                    rows.append(dict(json.loads(result.stdout), repeat=repeat, size=size, order=order.index(size)+1))
            return rows, failures
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(pair, repeat, i, c) for repeat in range(1, args.repeats + 1)
                       for i, c in enumerate(fixtures) if any((repeat, c['case'], s) not in done for s in (10, 500))]
            for future in as_completed(futures):
                rows, failures = future.result()
                report['trials'].extend(rows)
                report['infrastructure_failures'].extend(failures)
                save()
                for row in rows:
                    print(row['repeat'], row['case'], row['size'], row['execution_pass'], row['pass'], flush=True)
                for failure in failures:
                    print('Incomplete cell', failure, flush=True)
        report['spent_or_reserved_usd'] = round(float(ledger.read_text()), 7)
        save()
        if len(report['trials']) != len(fixtures) * 2 * args.repeats:
            raise SystemExit('Incomplete comparison. Inspect recorded errors before resuming.')
        verified_pairs(report)
