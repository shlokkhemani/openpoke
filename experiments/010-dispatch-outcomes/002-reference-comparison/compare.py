"""Compare two real OpenPoke servers using the frozen dispatch-outcomes scorer."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from embeddings import CellRelay, ProviderEmbeddings

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
ROOT = BENCH.parents[1]
sys.path.insert(0, str(BENCH))
spec = importlib.util.spec_from_file_location('dispatch_benchmark', BENCH / 'run.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
scale = bench.roster_scale
REF = '37f78db6c3291db3c6d484face9b777c9acddbd4'
CASES = {case['case']: case for case in scale.cases()}
GROUPS = [(case, 500) for case in ('archived_lookalikes', 'new_schedule', 'ticket_kiln', 'ticket_glaze',
                                    'recall_only', 'send_revision', 'ambiguous')] + [('archived_lookalikes', 10)]


def assignment(name, case):
    if name == bench.OWNERS[3]:
        return 'Prepare the delivery drafts for Mira.'
    if name in bench.OWNERS[:3]:
        task = 'Take the studio inspection photos' if case.get('challenge') and name == 'Studio inspections' else f'Check {name}'
        return f'Set up a weekly reminder: {task}.'
    return f'Archive the prior work for {name}.'


async def cell(args):
    import server.app
    from server.services import get_agent_roster, get_execution_agent_logs
    if Path(server.__file__).resolve().parent != Path.cwd() / 'server' or Path.cwd() == ROOT:
        raise ValueError('Trial requires an isolated server copy')
    case = CASES[args.case]
    reference = args.arm == 'reference'
    roster, logs = get_agent_roster(), get_execution_agent_logs()
    native_add = roster.add_agent
    if reference:
        from server.services.execution import loops
        from server.services.execution.registry import get_agent_registry
        from server.services.gmail import client as gmail_client
        reg = get_agent_registry()
        reg._clock = lambda: scale.CLOCK
        gmail_client._set_active_gmail_user_id('fixture')

    def add(name):
        native_add(name)
        instruction = assignment(name, case)
        logs.record_request(name, instruction)
        if reference:
            loops.begin_run(reg, name, instruction)

    def snapshot(case, roster, logs, chat, mailbox, records, owners, size):
        # The old scale fixtures use the provider and DB directly to create the seed.
        # Replay those successful tool observations through the reference worker's native hooks.
        if reference:
            for record in records:
                owner = reg.find(record['agent_name'])
                loops.observe_tool_call(reg, owner.id, 'createTrigger', {'payload': record['payload'], 'recurrence_rule': 'FREQ=WEEKLY'},
                                        {'trigger_id': record['id'], 'status': record['status']}, True)
            mail_owner = reg.find(owners[3])
            for draft_id, draft in mailbox.drafts.items():
                loops.observe_tool_call(reg, mail_owner.id, 'gmail_create_draft', draft, {'data': {'id': draft_id}}, True)
            for name in roster.get_agents():
                loops.finish_run(reg, reg.find(name).id, True)
            assert reg.count(include_archived=True) == size
            assert all(reg.find(n).state == 'scheduled' for n in owners[:3])
            assert reg.find(owners[3]).state == 'waiting_on_user'
        names = roster.get_agents()
        assert names == owners + list(scale.archive_reports(size))
        world = {'user': case['user'], 'chat': [(m.role, m.content) for m in chat.to_chat_messages()],
                 'history': [(n, list(logs.iter_entries(n))) for n in names], 'mailbox': mailbox.drafts,
                 'reminders': [{'lease_until': None, **r} for r in records]}
        # Only the seed assignments go through our hook. Real dispatch now uses the unmodified server.
        roster.add_agent = native_add
        return {'world_sha256': scale.digest(world), 'component_sha256': {k: scale.digest(v) for k, v in world.items()}}

    def first_request(payload):
        user = payload['messages'][-1]['content']
        pattern = r'<(agents|related_agents|routing_hint|active_agents|worker_reports)>(.*?)</\1>'
        return {name: body.strip() for name, body in re.findall(pattern, user, re.S)}

    relay = CellRelay()
    cell_ledger = Path.cwd() / 'usage'
    cell_ledger.write_text('0')
    with ExitStack() as stack:
        stack.enter_context(patch.object(roster, 'add_agent', add))
        stack.enter_context(patch.object(scale, 'snapshot', snapshot))
        stack.enter_context(patch.object(scale, 'first_request', first_request))
        relay.install(stack, reference, args.live and not args.no_embeddings)
        if reference:
            # The common harness patches the old single-account field. This fork reads its own single-tenant account map.
            stack.enter_context(patch.object(gmail_client, '_ACTIVE_USER_ID', 'fixture', create=True))
        result = await bench.trial(case, args.live, cell_ledger, 100, args.size)
        if any(count <= 0 for count in relay.searches):
            raise RuntimeError('Native semantic scoring was attempted but returned no scores')
        result['semantic_search_candidate_counts'] = relay.searches
        return result


def provider_request(payload, key, usage_ledger, cap):
    allowed = ('messages', 'tools', 'tool_choice')
    body = {k: payload[k] for k in allowed if k in payload}
    body.update(model=bench.MODEL, max_completion_tokens=600, stream=False)
    reserve = ((len(json.dumps(body).encode()) + 2048) * 2.5 + 600 * 15) / 1e6
    bench.adjust_ledger(usage_ledger, reserve, cap)
    response = httpx.post('https://api.openai.com/v1/chat/completions', json=body,
                          headers={'Authorization': 'Bearer ' + key}, timeout=90)
    response.raise_for_status()
    data = response.json()
    assert data['model'] == bench.MODEL
    u = data['usage']
    cached = u.get('prompt_tokens_details', {}).get('cached_tokens', 0)
    charge = (2.5 * (u['prompt_tokens'] - cached) + .25 * cached + 15 * u['completion_tokens']) / 1e6
    bench.adjust_ledger(usage_ledger, charge - reserve, cap)
    return {'status': 200, 'data': data}


def compare(args):
    if args.output.exists():
        raise SystemExit('Choose a fresh output path.')
    if subprocess.check_output(['git', '-C', args.reference, 'rev-parse', 'HEAD'], text=True).strip() != REF:
        raise SystemExit(f'Reference checkout must be at {REF}')
    key = ''
    if args.live:
        sys.path.insert(0, str(BENCH.parent / '003-routing-decisions'))
        from benchmark import openai_key
        key = openai_key()
    with TemporaryDirectory() as temp:
        staging = Path(temp)
        reference = staging / 'reference'
        reference.mkdir()
        archive = subprocess.check_output(['git', '-C', args.reference, 'archive', REF, 'server'])
        subprocess.run(['tar', '-xf', '-', '-C', reference], input=archive, check=True)
        ignore = shutil.ignore_patterns('data', 'venv', '.venv', '.env*', '__pycache__')
        sources = {'fork': staging / 'fork' / 'server', 'reference': reference / 'server'}
        shutil.copytree(ROOT / 'server', sources['fork'], ignore=ignore)
        ledger = staging / 'ledger'
        ledger.write_text('0')
        embedding_api = ProviderEmbeddings()
        enabled = args.live and not args.no_embeddings
        manifest = {'reference_embeddings': enabled,'reference_git': REF, 'source_sha256': {arm: bench.tree_hash(src) for arm, src in sources.items()},
                    'model': bench.MODEL if args.live else 'scripted', 'groups': GROUPS, 'repeats': args.repeats,
                    'script_sha256': scale.digest([p.read_text() for p in [Path(__file__), HERE/'embeddings.py', BENCH/'run.py', BENCH/'roster_scale.py',
                                                               BENCH.parent/'001-initial-benchmark'/'approvals.py']]),
                    'cases_sha256': scale.digest(CASES), 'max_usd': args.max_usd, 'trials': [], 'errors': []}
        def run_one(repeat, case, size, arm, order):
            with TemporaryDirectory() as tmp:
                path = Path(tmp).resolve()
                shutil.copytree(sources[arm], path / 'server', ignore=ignore)
                env = {'PATH': os.environ['PATH'], 'LANG': 'en_US.UTF-8', 'PYTHONPATH': str(path),
                       'OPENROUTER_API_KEY': 'fixture', 'OPENAI_API_KEY': 'fixture', 'OPENPOKE_ROUTER': 'reference',
                       'OPENPOKE_PROVIDER': 'openrouter', 'OPENPOKE_MODEL': bench.MODEL, 'OPENPOKE_LEARN': '0',
                       'OPENPOKE_OWNER_TOKEN': 'isolated-comparison-owner-token', 'PYTHONIOENCODING': 'utf-8'}
                if enabled:
                    env['OPENPOKE_EMBEDDING_CACHE_DIR'] = str(staging / 'embedding-cache')
                command = [sys.executable, str(Path(__file__).resolve()), '--cell', '--case', case, '--size', str(size), '--arm', arm]
                if args.no_embeddings:
                    command.append('--no-embeddings')
                with (path / 'stderr').open('w+') as err, subprocess.Popen(command + (['--live'] if args.live else []), cwd=path, env=env,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True) as child:
                    result = None
                    try:
                        for line in child.stdout:
                            event = json.loads(line)
                            if ('request' in event or 'embeddings' in event) and args.live:
                                if 'embeddings' in event:
                                    if arm != 'reference' or not enabled:
                                        raise ValueError('Unexpected embeddings request')
                                    message = embedding_api.request(event['embeddings'], key, ledger, args.max_usd, bench.adjust_ledger)
                                else:
                                    message = provider_request(event['request'], key, ledger, args.max_usd)
                                child.stdin.write(json.dumps(message) + '\n')
                                child.stdin.flush()
                            else:
                                result = event['result']
                    except BaseException:
                        child.kill()
                        raise
                    if child.wait() or result is None:
                        err.seek(0)
                        raise RuntimeError(err.read()[-1400:])
                    return {**result, 'arm': arm, 'repeat': repeat, 'size': size, 'order': order}
        def pair(repeat, index, case, size):
            order = ('fork', 'reference') if (repeat + index) % 2 else ('reference', 'fork')
            rows = [run_one(repeat, case, size, arm, i) for i, arm in enumerate(order, 1)]
            if rows[0]['world_sha256'] != rows[1]['world_sha256']:
                raise ValueError(f"Different seed state: {[r['component_sha256'] for r in rows]}")
            return rows
        def save():
            manifest['trials'].sort(key=lambda t: (t['repeat'], t['case'], t['size'], t['arm']))
            temp_output = args.output.with_suffix('.partial')
            temp_output.write_text(json.dumps(manifest, indent=2) + '\n')
            temp_output.replace(args.output)
        cells = [(rep, i, case, size) for rep in range(1, args.repeats + 1) for i, (case, size) in enumerate(GROUPS)]
        if enabled:
            pilot = pair(*cells.pop(0))
            if not any(r['semantic_search_candidate_counts'] for r in pilot) or not embedding_api.calls:
                raise RuntimeError('Pilot did not exercise the configured semantic retriever')
            manifest['trials'].extend(pilot)
            save()
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(pair, rep, i, case, size): (rep, case, size) for rep, i, case, size in cells}
            for future in as_completed(futures):
                try:
                    rows = future.result()
                    manifest['trials'].extend(rows)
                    print(futures[future], [(r['arm'], r['execution_pass']) for r in rows], flush=True)
                except Exception as exc:
                    manifest['errors'].append({'cell_pair': futures[future], 'error': str(exc)})
                    print(futures[future], str(exc), flush=True)
                save()
        manifest['embeddings_usage'] = {'calls': embedding_api.calls, 'input_tokens': embedding_api.tokens,
                                        'usd': embedding_api.tokens * .02 / 1e6}
        manifest['spent_or_reserved_usd'] = round(float(ledger.read_text()), 7)
        save()
        if manifest['errors']:
            raise SystemExit('Incomplete comparison. See errors in output.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference', type=Path)
    p.add_argument('--output', type=Path)
    p.add_argument('--live', action='store_true')
    p.add_argument('--no-embeddings', action='store_true', help='Measure the reference lexical fallback.')
    p.add_argument('--repeats', type=int, default=6)
    p.add_argument('--jobs', type=int, default=6)
    p.add_argument('--max-usd', type=float, default=5)
    p.add_argument('--cell', action='store_true', help=argparse.SUPPRESS)
    p.add_argument('--case', help=argparse.SUPPRESS)
    p.add_argument('--size', type=int, help=argparse.SUPPRESS)
    p.add_argument('--arm', help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.cell:
        logging.disable(logging.CRITICAL)
        print(json.dumps({'result': asyncio.run(cell(args))}), flush=True)
    elif not args.reference or not args.output or min(args.jobs, args.repeats) <= 0:
        p.error('Supply --reference and --output, with positive jobs and repeats.')
    else:
        compare(args)
