"""Check the routing score without calling a model."""
import unittest

from benchmark import DATA, grade


class RoutingEvaluatorTest(unittest.TestCase):
    def score(self, case_id, names=(), created=(), replies=()):
        case = next(c for c in DATA["cases"] if c["id"] == case_id)
        handoffs = [{"name": n, "created": n in created} for n in names]
        return grade(case, handoffs, replies)[1]

    def test_hidden_log_changes_the_owner(self):
        handoff = ["Alice / Tokyo invoice"]
        self.assertTrue(self.score("paired-tokyo", handoff))
        self.assertFalse(self.score("paired-kyoto", handoff))

    def test_multiple_owners(self):
        owners = ["Bob / Travel approval", "Alice / Travel dates"]
        self.assertTrue(self.score("two-prerequisites", owners[::-1]))
        self.assertFalse(self.score("two-prerequisites", owners[:1]))
        self.assertFalse(self.score("two-prerequisites", owners + ["Friday digest"]))

    def test_create_requires_a_new_name(self):
        self.assertFalse(self.score("new-reminder", ["Friday digest"]))
        self.assertTrue(self.score("new-reminder", ["Basil"], ["Basil"]))
        self.assertFalse(self.score("new-reminder", ["Basil", "Friday digest"], ["Basil"]))

    def test_clarify_and_no_handoff_are_different(self):
        self.assertTrue(self.score("ambiguous", replies=["Tokyo or Kyoto?"]))
        self.assertFalse(self.score("ambiguous", replies=["Anything else?"]))
        self.assertFalse(self.score("ambiguous", ["Alice / Tokyo invoice"], replies=["Which draft?"]))
        self.assertTrue(self.score("no-work"))
        self.assertFalse(self.score("no-work", ["Friday digest"]))


if __name__ == "__main__":
    unittest.main()
