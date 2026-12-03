"""Exercise production interaction and worker entry points in an isolated server."""
import asyncio
import json
import logging
import sys
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import httpx
import server.app
from server.agents.execution_agent import batch_manager
from server.agents.execution_agent.runtime import ExecutionAgentRuntime
from server.agents.interaction_agent import runtime, tools
from server.models import ChatRequest
from server.routes.chat import chat_history, chat_send
from server.services import get_agent_roster, get_conversation_log, get_execution_agent_logs

CANDIDATE = sys.argv.pop() == "candidate"
STARTED = "I’m working on your request now."
FAILED = "I couldn’t start that task."
FALLBACK = "I couldn’t complete that request."
logging.disable(logging.CRITICAL)


def completion(content="", calls=()):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [
            {"id": str(i), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(calls)]
    return {"choices": [{"message": message}]}


def dispatch(name):
    return ("send_message_to_agent", {"agent_name": name, "instructions": "Check the latest update."})


def user_replies():
    return [m.content for m in chat_history().messages if m.role == "assistant"]


class StatusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        get_conversation_log().clear()
        get_agent_roster().clear()
        get_execution_agent_logs().clear_all()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(httpx.AsyncClient, "send", side_effect=AssertionError("External request")))
        self.callbacks = self.stack.enter_context(patch.object(tools._EXECUTION_BATCH_MANAGER,
                                                               "_dispatch_to_interaction_agent", new_callable=AsyncMock))
        self.worker = self.stack.enter_context(patch.object(ExecutionAgentRuntime, "_make_llm_call", new_callable=AsyncMock))
        self.worker.return_value = completion("Fixture result.")

    def router(self, *responses):
        return self.stack.enter_context(patch.object(runtime.InteractionAgentRuntime, "_make_llm_call",
                                                     new=AsyncMock(side_effect=responses)))

    async def wait_for(self, condition):
        async def poll():
            while not condition():
                await asyncio.sleep(.001)
        await asyncio.wait_for(poll(), 3)

    async def test_unbacked_message_tool_and_plain_final_text(self):
        for promise in ["I’m checking now.", "I’ll chase the paperwork and get back to you."]:
            for scripted in [[completion(promise)],
                             [completion(calls=[("send_message_to_user", {"message": promise})]), completion()]]:
                with self.subTest(promise=promise, tool=len(scripted)>1):
                    get_conversation_log().clear()
                    self.router(*scripted)
                    result = await runtime.InteractionAgentRuntime().execute("Check the latest approval.")
                    self.assertTrue(result.success)
                    self.assertEqual(user_replies(), [FALLBACK if CANDIDATE else promise])
                    self.assertEqual(result.response, user_replies()[-1])
        self.worker.assert_not_awaited()

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_queue_does_not_announce_start_or_duplicate_two_workers(self):
        manager = tools._EXECUTION_BATCH_MANAGER
        register = manager._register_pending_execution
        release = asyncio.Event()
        async def delay(*args):
            await release.wait()
            return await register(*args)
        self.stack.enter_context(patch.object(manager, "_register_pending_execution", delay))
        self.router(completion(calls=[dispatch("A"), dispatch("B")]), completion("Already working."))
        result = await runtime.InteractionAgentRuntime().execute("Check both threads.")
        self.assertEqual(result.execution_agents_used, 2)
        self.assertEqual(result.response, "")
        self.assertEqual(user_replies(), [])
        release.set()
        await self.wait_for(lambda: self.worker.await_count == 2 and self.callbacks.await_count)
        self.assertEqual(user_replies(), [STARTED])

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_worker_constructor_failure(self):
        self.stack.enter_context(patch.object(batch_manager, "ExecutionAgentRuntime", side_effect=ValueError("cannot start")))
        self.router(completion(calls=[dispatch("A")]), completion())
        await runtime.InteractionAgentRuntime().execute("Check my thread.")
        await self.wait_for(lambda: FAILED in user_replies())
        self.assertEqual(user_replies(), [FAILED])
        self.worker.assert_not_awaited()

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_one_worker_starts_and_another_cannot_prepare(self):
        from server.agents.execution_agent.agent import ExecutionAgent

        prepare = ExecutionAgent.build_system_prompt_with_history
        def sometimes_fails(agent):
            if agent.name == "B":
                raise RuntimeError("unreadable worker history")
            return prepare(agent)
        self.stack.enter_context(patch.object(ExecutionAgent, "build_system_prompt_with_history", sometimes_fails))
        self.router(completion(calls=[dispatch("A"), dispatch("B")]), completion())
        await runtime.InteractionAgentRuntime().execute("Check both threads.")
        await self.wait_for(lambda: FAILED in user_replies() and STARTED in user_replies())
        self.assertCountEqual(user_replies(), [STARTED, FAILED])
        self.worker.assert_awaited_once()

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_running_worker_can_later_fail(self):
        self.worker.side_effect = RuntimeError("fixture model unavailable")
        self.router(completion(calls=[dispatch("A")]), completion())
        await runtime.InteractionAgentRuntime().execute("Check my thread.")
        await self.wait_for(lambda: self.callbacks.await_count)
        self.assertEqual(user_replies(), [STARTED])
        self.assertIn("[FAILED]", self.callbacks.await_args.args[0])

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_overlapping_user_turns_each_get_one_update(self):
        release = asyncio.Event()
        async def slow_worker(*args, **kwargs):
            await release.wait()
            return completion("Done")
        self.worker.side_effect = slow_worker
        self.router(completion(calls=[dispatch("A")]), completion(), completion(calls=[dispatch("B")]), completion())
        await runtime.InteractionAgentRuntime().execute("Check A")
        await self.wait_for(lambda: self.worker.await_count == 1)
        await runtime.InteractionAgentRuntime().execute("Check B")
        await self.wait_for(lambda: self.worker.await_count == 2)
        self.assertEqual(user_replies(), [STARTED, STARTED])
        release.set()
        await self.wait_for(lambda: self.callbacks.await_count)

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_direct_quote_and_clarification_need_no_worker(self):
        get_conversation_log().record_reply("Bob approved $2,400.")
        self.router(completion(calls=[("send_message_to_user", {"kind": "quote","quote":"Bob approved $2,400."})]),
                    completion(), completion(calls=[("send_message_to_user", {"kind":"choose"})]), completion())
        agent = runtime.InteractionAgentRuntime()
        await agent.execute("What was the approved budget?")
        await agent.execute("Send one of the two.")
        self.assertEqual(user_replies()[1:], ['From the saved record: “Bob approved $2,400.”', "Which one do you mean?"])
        self.worker.assert_not_awaited()

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_user_cannot_invent_a_source_or_use_draft_as_a_status(self):
        fake = "I’m checking now."
        self.router(completion(calls=[("send_message_to_user", {"kind":"quote", "quote":fake}),
                                      ("send_message_to_user", {"kind":"details","quote":fake}),
                                      ("send_draft", {"to":"A", "subject":fake, "body":fake})]), completion(fake))
        await runtime.InteractionAgentRuntime().execute(fake)
        self.assertEqual(user_replies(), [FALLBACK])

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_callback_without_a_new_worker_cannot_publish_progress(self):
        fake = "I'll get on that."
        self.router(completion(calls=[("send_message_to_user", {"message": fake})]), completion(fake))
        result = await runtime.InteractionAgentRuntime().handle_agent_message("A completed its task.")
        self.assertEqual(result.response, FALLBACK)
        self.assertEqual(user_replies(), [FALLBACK])

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_actual_worker_callback_can_deliver_result(self):
        async def deliver(payload):
            await runtime.InteractionAgentRuntime().handle_agent_message(payload)
        self.callbacks.side_effect = deliver
        self.router(completion(calls=[dispatch("A")]), completion(),
                    completion(calls=[("send_message_to_user", {"kind":"quote","quote":"Fixture result."})]), completion())
        await runtime.InteractionAgentRuntime().execute("Check my thread.")
        await self.wait_for(lambda: len(user_replies()) == 2)
        self.assertEqual(user_replies(), [STARTED, 'From the saved record: “Fixture result.”'])

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_callback_presents_the_received_draft(self):
        args = {"to":"bob@example.test", "subject":"Budget", "body":"Please review the budget."}
        self.router(completion(calls=[("send_draft", args), ("send_message_to_user", {"kind":"confirm"})]),
                    completion("I'm going to send that now."))
        await runtime.InteractionAgentRuntime().handle_agent_message(
            "Draft for bob@example.test. Subject: Budget. Body: Please review the budget.")
        self.assertEqual(user_replies(), ["To: bob@example.test\nSubject: Budget\n\nPlease review the budget.",
                                         "Would you like me to proceed?"])
        self.worker.assert_not_awaited()

    @unittest.skipUnless(CANDIDATE, "candidate protocol")
    async def test_chat_post_and_public_history(self):
        self.router(completion("I'll look into that for you."))
        response = await chat_send(ChatRequest(messages=[{"role":"user","content":"Check my thread."}]))
        self.assertEqual(response.status_code, 202)
        await self.wait_for(lambda: len(user_replies()) == 1)
        self.assertEqual(user_replies(), [FALLBACK])


if __name__ == "__main__":
    unittest.main()
