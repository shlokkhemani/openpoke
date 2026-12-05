"""Offline negative controls for the handoff and mailbox evaluators."""

import asyncio
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from compare import HERE, run_case


async def scripted_trial(draft_id):
    async def respond(client, request, **kwargs):
        payload = json.loads(request.content)
        last = payload["messages"][-1]
        tools = {t["function"]["name"] for t in payload["tools"]}
        message = {"role": "assistant", "content": "Done."}
        if last["role"] == "user":
            if "send_message_to_agent" in tools and "<new_user_message>" in last["content"]:
                tool = "send_message_to_agent"
                args = {"agent_name": "Alice / Kyoto invoice", "instructions": "Send the draft."}
            elif "gmail_execute_draft" in tools:
                tool = "gmail_execute_draft"
                args = {"draft_id": draft_id}
            else:
                tool = None
            if tool:
                message["tool_calls"] = [{"id": "fixture-call", "type": "function", "function": {
                    "name": tool, "arguments": json.dumps(args)}}]
        return httpx.Response(200, request=request, json={"choices": [{"message": message}]})

    # The real runtime interprets these tool calls. The fake transport handles every request.
    with patch.object(httpx.AsyncClient, "send", respond):
        return await run_case("earlier", 10, True)


class EvaluatorTest(unittest.TestCase):
    def test_wrong_owner_is_detected_even_if_the_right_draft_is_sent(self):
        for selected, expect_correct_draft in [("r-401", True), ("r-402", False)]:
            with self.subTest(draft=selected), TemporaryDirectory() as tmp:
                shutil.copytree(HERE.parents[1] / "server", Path(tmp) / "server",
                                ignore=shutil.ignore_patterns("data", ".env*", "venv", ".venv", "__pycache__"))
                env = {**os.environ, "PYTHONPATH": tmp, "OPENROUTER_API_KEY": "offline", "COMPOSIO_API_KEY": ""}
                out = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--fixture", selected],
                                              cwd=tmp, env=env, text=True)
                row = json.loads(out)
                self.assertEqual(row["worker_handoffs"], ["Alice / Kyoto invoice"])
                self.assertEqual(row["actual_sent"], [selected])
                self.assertFalse(row["routing_correct"])
                self.assertEqual(row["draft_effect_correct"], expect_correct_draft)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        logging.disable(logging.WARNING)
        print(json.dumps(asyncio.run(scripted_trial(sys.argv[2]))))
    else:
        unittest.main()
