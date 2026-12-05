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
    async def test_previous_reply_breaks_supplier_ties_before_the_cutoff(self):
        names = [f"Supplier / Archive {i:03}" for i in range(498)] + ["Supplier / Mistral", "Supplier / Zephyr"]
        with TemporaryDirectory() as tmp:
            store = ExecutionAgentLogStore(Path(tmp))
            with patch.object(agent, "_load_agent_names", return_value=names), patch.object(
                agent, "get_execution_agent_logs", return_value=store
            ), patch.object(agent, "find_open_work", return_value=([], False)):
                for report in ("Message sent.", "Awaiting a reply."):
                    for name in names:
                        store.record_agent_response(name, report)
                    for supplier in ("Zephyr", "Mistral"):
                        with self.subTest(report=report, supplier=supplier):
                            history = f"<poke_reply>I emailed {supplier} about the delivery.</poke_reply>"
                            message = await agent.prepare_user_message("Did that supplier reply?", history)
                            selected = roster(message)
                            self.assertEqual(len(selected), 5)
                            self.assertEqual(selected[0], f"Supplier / {supplier}")

                history = "<poke_reply>I emailed Zephyr about the delivery.</poke_reply>"
                new_topic = await agent.prepare_user_message("Did any supplier reply?", history)
                self.assertEqual(roster(new_topic), names[:5])
                named = await agent.prepare_user_message("Did that supplier Mistral reply?", history)
                self.assertEqual(roster(named)[0], "Supplier / Mistral")

    async def test_named_owner_survives_unrelated_reply_reports(self):
        with TemporaryDirectory() as tmp:
            store = ExecutionAgentLogStore(Path(tmp))
            owner = "Email to Alice"
            names = [owner] + [f"Archive {i:03}" for i in range(499)]
            store.record_request(owner, "Invite Alice to lunch by email.")
            store.record_agent_response(owner, "Lunch invitation sent. Awaiting a response.")
            for i, name in enumerate(names[1:]):
                store.record_agent_response(name, "No reply yet." if i % 5 == 0 else "Filed.")
            for size in (10, 500):
                with self.subTest(size=size), patch.object(agent, "_load_agent_names", return_value=names[:size]), patch.object(
                    agent, "get_execution_agent_logs", return_value=store
                ), patch.object(agent, "find_open_work", return_value=([], False)):
                    messages = await agent.prepare_user_message("Did Alice reply yet?", "")
                    selected = roster(messages)
                    self.assertIn(owner, selected)
                    self.assertLessEqual(len(selected), 5)
            with patch.object(tools, "get_agent_roster") as saved, patch.object(tools, "get_execution_agent_logs", return_value=store):
                saved.return_value.get_agents.return_value = names
                found = tools.handle_tool_call("search_worker_history", {"query": "alice"})
            self.assertEqual([match["agent_name"] for match in found.payload["matches"]], [owner])
            self.assertFalse(found.payload["matches"][0].get("excerpt"))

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
