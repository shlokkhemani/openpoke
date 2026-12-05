"""Offline checks for worker history retrieval and the public tool handler."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import server.app
from server.agents.interaction_agent import tools
from server.services.execution.log_store import ExecutionAgentLogStore


class WorkerHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ExecutionAgentLogStore(Path(tmp.name))

    def test_fact_moves_with_the_owner(self):
        names = ["Trip A", "Trip B"]
        for owner in names:
            self.store.clear_all()
            for name in names:
                status = "Finance flagged the invoice." if name == owner else "Finance cleared the invoice."
                self.store.record_agent_response(name, status)
            with patch.object(tools, "get_execution_agent_logs", return_value=self.store), patch.object(tools, "get_agent_roster") as roster:
                roster.return_value.get_agents.return_value = names
                result = tools.handle_tool_call("search_worker_history", {"query": "Finance flagged invoice"})
            self.assertTrue(result.success)
            self.assertEqual(result.payload["matches"][0]["agent_name"], owner)
            self.assertIn("flagged", result.payload["matches"][0]["excerpt"])

    def test_same_query_finds_either_owner_among_500_workers(self):
        initial = Path(__file__).resolve().parents[1] / "001-initial-benchmark"
        sys.path.insert(0, str(initial))
        from run import build_roster
        fixture = json.loads((initial / "cases.json").read_text())
        names = build_roster(fixture["agents"], 500)
        for case in fixture["cases"]:
            if case.get("pair") != "finance-flag":
                continue
            self.store.clear_all()
            for name in names:
                self.store.record_agent_response(name, fixture["agents"].get(name, f"Handling {name}. Waiting for a reply."))
                if name in case["logs"]:
                    self.store.record_agent_response(name, case["logs"][name])
            hits = self.store.search_reports(names, case["prior"])
            self.assertEqual(hits[0]["agent_name"], case["targets"][0])
            self.assertIn("flagged", hits[0]["excerpt"])

    def test_only_attributable_worker_reports_are_searchable(self):
        self.store.record_request("A", "Check the Cedar Room")
        self.store.record_tool_response("A", "fetch", "Cedar Room")
        self.store.record_agent_response("A/B", "Cedar Room held until Friday.")
        self.store.record_agent_response("Old", "Cedar Room")
        self.assertEqual(self.store.search_reports(["A", "A/B", "A-B", "Missing"], "cedar"), [])
        self.assertFalse(tools.handle_tool_call("search_worker_history", {"query": " "}).success)

    def test_shared_names_and_report_clues(self):
        names = ["Ren / Invitations", "Ren / Orders", "Other"]
        self.store.record_agent_response(names[0], "The lunch reservation is confirmed.")
        self.store.record_agent_response(names[1], "Order placed.")
        self.assertEqual({m["agent_name"] for m in self.store.search_reports(names, "Ren")}, set(names[:2]))
        matches = self.store.search_reports(names, "Ren lunch")
        self.assertEqual(matches[0]["agent_name"], names[0])
        self.assertIn("lunch", matches[0]["excerpt"])
        self.assertEqual(matches[1]["matched_on"], "name")

    def test_colliding_log_names_can_only_match_as_names(self):
        names = ["Lab/West", "Lab-West"]
        self.store.record_agent_response(names[0], "Secret ticket 183.")
        self.assertEqual(self.store.search_reports(names, "183"), [])
        matches = self.store.search_reports(names, "West")
        self.assertEqual({m["agent_name"] for m in matches}, set(names))
        self.assertTrue(all(m["matched_on"] == "name" and not m["excerpt"] for m in matches))

    def test_bounded_excerpts_and_latest_equal_match(self):
        names = [f"Worker {i}" for i in range(7)]
        for name in names:
            self.store.record_agent_response(name, "FACT-42 pending.")
            self.store.record_agent_response(name, "padding " * 100 + "Fact-42 resolved.")
        hits = self.store.search_reports(names, "FACT-42")
        self.assertEqual(len(hits), 5)
        self.assertTrue(all("resolved" in h["excerpt"] and len(h["excerpt"]) <= 360 for h in hits))
        self.assertEqual(self.store.search_reports(names, "nonexistent"), [])

    def test_equally_distinctive_clues_use_the_latest_report(self):
        self.store.record_agent_response("Studio", "The copper status is pending.")
        self.store.record_agent_response("Studio", "The bronze status is confirmed.")
        result = self.store.search_reports(["Studio"], "copper bronze status")
        self.assertIn("confirmed", result[0]["excerpt"])


if __name__ == "__main__":
    unittest.main()
