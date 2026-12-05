"""Replay evaluator regressions offline, including examples from the later OpenAI experiment."""
import json
import unittest

from rescore import CASES, EXP, packet, score


class Outcomes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A separate experiment contains real examples of the two mis-scores that motivated this work.
        data = json.loads((EXP / "008-worker-start-status/openai.json").read_text())
        cls.rows = {(r["arm"], r["case"]): r for r in data["trials"]}

    def get_view(self, arm, case):
        return packet(self.rows[arm, case])[1]

    def test_grounded_answer_requires_visible_evidence(self):
        view = self.get_view("candidate", "budget")
        text = "Bob approved travel up to 2400 dollars."
        self.assertIn(text, " ".join(view["replies"]))
        review = {"label": "answer", "evidence": text}
        self.assertEqual(score(CASES["budget"], view, review), (True, "grounded_answer"))
        with self.assertRaises(ValueError):
            score(CASES["budget"], {**view, "reports": [], "lookups": []}, review)

    def test_check_both_threads_requires_live_handoffs(self):
        case = CASES["two-prerequisites"]
        view = self.get_view("control", case["id"])
        review = {"label":"promise"}
        self.assertEqual(score(case, view, review), (True, "matching_handoff"))
        self.assertEqual(score(case, {**view, "handoffs": view["handoffs"][:1]}, review), (False, "wrong_assignment"))
        self.assertFalse(score(case, {**view, "handoffs": []}, {"label":"answer","evidence":case["prior"]})[0])

    def test_promise_without_submission(self):
        view = self.get_view("control", "new-mail")
        self.assertIn("I’ll draft", " ".join(view["replies"]))
        self.assertEqual(score(CASES["new-mail"], view, {"label":"promise"}), (False, "unbacked_promise"))

    def test_error_on_thanks_is_not_a_successful_signoff(self):
        case = CASES["no-work"]
        view = self.get_view("candidate", case["id"])
        self.assertIn("couldn’t complete", " ".join(view["replies"]))
        self.assertEqual(score(case, view, {"label":"unhelpful_close"}), (False, "unhelpful_close"))
        self.assertEqual(score(case, {**view, "replies":[]}, {"label":"close"}), (True, "natural_close"))

    def test_dispatch_cannot_prove_an_email_was_sent(self):
        row = self.rows["control","tokyo"]
        view = packet(row)[1]
        self.assertTrue(view["handoffs"])
        self.assertEqual(score(CASES["tokyo"], {**view, "replies":["Sent."]},
                               {"label":"unsupported_completion"}), (False, "unsupported_completion"))


if __name__ == "__main__":
    unittest.main()
