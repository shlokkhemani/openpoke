"""Check the fresh-case evaluator without sending API requests."""
import unittest

from run import FRESH, fresh_grade


class FreshDecisionTests(unittest.TestCase):
    def score(self, case_id, text, handoffs=()):
        case = next(c for c in FRESH["cases"] if c["id"] == case_id)
        return fresh_grade(case, handoffs, [text], None)[1]

    def test_grounded_answer_requires_fact(self):
        self.assertTrue(self.score("known-reference", "It's GL-104."))
        self.assertFalse(self.score("known-reference", "I'm checking now."))
        self.assertFalse(self.score("known-room", "Juniper Hall.", ["Mei / Workshop"]))

    def test_question_requires_choice_and_no_dispatch(self):
        self.assertTrue(self.score("choose-thread", "Which thread should I pull it from?"))
        self.assertFalse(self.score("choose-thread", "Should I get started?"))
        self.assertFalse(self.score("choose-booking", "Gallery or hall?", ["Dara / Hall booking"]))


if __name__ == "__main__":
    unittest.main()
