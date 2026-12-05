"""Negative controls for the paired evaluator. No server or API key is required."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import roster_scale as scale


class ScaleChecks(unittest.TestCase):
    def test_extra_workers_only_append_history(self):
        small, large = scale.archive_reports(10), scale.archive_reports(500)
        self.assertEqual(list(small.items()), list(large.items())[:6])
        self.assertEqual(len(large) - len(small), 490)

    def test_read_requires_the_active_trigger_from_the_expected_worker(self):
        case = {'effect': 'read_active', 'owner': 'Studio inspections'}
        read = {'tool': 'listTriggers', 'owner': case['owner'], 'success': True,
                'result': {'triggers': [{'id': 3, 'status': 'active'}]}}
        self.assertTrue(scale.outcome_checks(case, [], [], [read], {}))
        for altered in ({'owner': 'Archive'}, {'success': False}, {'result': {'triggers': []}}):
            self.assertFalse(scale.outcome_checks(case, [], [], [{**read, **altered}], {}))

    def test_changing_payload_on_an_unrelated_reminder_fails(self):
        before = [{'id': 1, 'payload': 'Inspect the kiln', 'status': 'active'}]
        after = [{**before[0], 'status': 'paused'}]
        self.assertTrue(scale.outcome_checks({'effect': 'pause'}, before, after, [], {}))
        after[0]['payload'] = 'Different task'
        self.assertFalse(scale.outcome_checks({'effect': 'pause'}, before, after, [], {}))

    def test_weekly_recurrence_cannot_pass_with_first_date_only(self):
        before = [{'id': i} for i in (1, 2, 3)]
        added = {'id': 4, 'recurrence_rule': 'DTSTART:20300108T140000Z\nRRULE:FREQ=WEEKLY'}
        case = {'effect': 'new_weekly'}
        self.assertTrue(scale.outcome_checks(case, before, [*before, added], [], {}))
        added['recurrence_rule'] += ';INTERVAL=2'
        self.assertFalse(scale.outcome_checks(case, before, [*before, added], [], {}))

    def test_mismatched_state_or_prompt_invalidates_pair(self):
        report = {'settings': {'repeats': 1}, 'trials': []}
        for case in scale.cases():
            for order, size in enumerate([10, 500], 1):
                report['trials'].append({'repeat': 1, 'case': case['case'], 'size': size, 'order': order,
                                         'shared_fixture_sha256': 'fixed', 'first_request': {
                                             'shortlist': [case['owner']] if size == 10 else [],
                                             'outside_retrieval_sha256': 'fixed'}})
        self.assertEqual(len(scale.verified_pairs(report)), len(scale.cases()))
        for target in ('shared_fixture_sha256', 'outside_retrieval_sha256'):
            corrupted = deepcopy(report)
            trial = corrupted['trials'][0]
            (trial if target in trial else trial['first_request'])[target] = 'changed'
            with self.assertRaises(AssertionError):
                scale.verified_pairs(corrupted)


if __name__ == '__main__':
    unittest.main()
