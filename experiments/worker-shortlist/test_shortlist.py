"""Offline checks for the five-name roster and full-history fallback."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import server.app
from server.agents.interaction_agent import agent, tools
from server.services.execution.log_store import ExecutionAgentLogStore


def roster(messages):
    turn = ElementTree.fromstring("<turn>" + messages[0]["content"] + "</turn>")
    return [e.attrib["name"] for e in turn.findall("active_agents/agent")]


class WorkerShortlistTest(unittest.IsolatedAsyncioTestCase):
    async def test_note_owners_remain_visible_and_full_history_is_searchable(self):
        with TemporaryDirectory() as tmp:
            store = ExecutionAgentLogStore(Path(tmp))
            names = [f"Ticket {n}" for n in range(12)]
            for name in names:
                store.record_agent_response(name, "Ticket pending.")
            store.record_agent_response("Ticket 9", "Supplier code cerulean.")
            with patch.object(agent, "_load_agent_names", return_value=names), patch.object(
                agent, "get_execution_agent_logs", return_value=store
            ):
                messages = await agent.prepare_user_message("Ticket status?", "")
            selected = roster(messages)
            self.assertEqual(len(set(selected)), 5)
            root = ElementTree.fromstring("<turn>" + messages[0]["content"] + "</turn>")
            self.assertTrue(all(e.attrib["agent"] in selected for e in root.findall("worker_reports/report")))
            self.assertNotIn("Ticket 9", selected)
            with patch.object(tools, "get_agent_roster") as saved, patch.object(tools, "get_execution_agent_logs", return_value=store):
                saved.return_value.get_agents.return_value = names
                result = tools.handle_tool_call("search_worker_history", {"query": "cerulean"})
            self.assertEqual(result.payload["matches"][0]["agent_name"], "Ticket 9")

    def test_name_matching_works_with_no_report(self):
        names = ["Alice / Tokyo invoice", "Bob / Kyoto invoice"]
        messages = agent.prepare_message_with_history("Tokyo", "", agent_names=names)
        self.assertEqual(roster(messages), [names[0]])

    def test_reference_uses_last_entry_but_a_new_topic_does_not(self):
        history = "<user_message>Berlin itinerary</user_message>\n<poke_reply>Kyoto invoice</poke_reply>"
        names = ["Berlin itinerary", "Kyoto invoice"]
        followup = agent.prepare_message_with_history("Send that one.", history, agent_names=names)
        self.assertEqual(roster(followup), ["Kyoto invoice"])
        new = agent.prepare_message_with_history("Plant a tree.", history, agent_names=names)
        self.assertEqual(roster(new), [])

    def test_callback_names_are_also_bounded(self):
        names = [f"Travel {n}" for n in range(12)]
        prompt = agent.prepare_message_with_history("[SUCCESS] Travel 9: complete", "", "agent", agent_names=names)
        self.assertIn("Travel 9", roster(prompt))
        self.assertLessEqual(len(roster(prompt)), 5)


if __name__ == "__main__":
    unittest.main()
