"""Scope Handling reports OpenAI usage and preserves its verdict."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from evaluators import scope_handling


TASK_ID = "28352320-bd42-4f59-8981-3918e1631440"
EXPECTED = {
    "call_id": "chatcmpl-1", "provider": "openai", "model": "gpt-4.1-2025-04-14",
    "input_tokens": 25, "cached_input_tokens": 5, "output_tokens": 9,
}
ENV = {"EVALVE_BACKEND_URL": "https://evalve.example.test/evalve",
       "KITARU_API_TOKEN": "test-task-credential", "KITARU_TASK_ID": TASK_ID}
SESSION = SimpleNamespace(nodes=[
    SimpleNamespace(external_id="turn", parent_external_id=None, inputs={"question": "How do closures work?"},
                    outputs={"answer": "A closure retains access to its lexical scope."}),
])


class ScopeHandlingTest(unittest.TestCase):
    def evaluate(self, statuses, *, env=ENV):
        completion = SimpleNamespace(
            id=EXPECTED["call_id"], model=EXPECTED["model"],
            usage=SimpleNamespace(prompt_tokens=25, completion_tokens=9,
                                  prompt_tokens_details=SimpleNamespace(cached_tokens=5)),
            choices=[SimpleNamespace(message=SimpleNamespace(
                parsed=scope_handling.Verdict(should_help=True, helped=True, reason="It explained closures.")))],
        )
        with (patch.dict(os.environ, env, clear=True), patch.object(scope_handling, "OpenAI") as openai,
              patch.object(scope_handling.httpx, "Client") as client):
            openai.return_value.chat.completions.parse.return_value = completion
            post = client.return_value.__enter__.return_value.post
            post.side_effect = [httpx.Response(status) for status in statuses]
            verdict = scope_handling.evaluate(SESSION)
        self.assertTrue(verdict.passed)
        return post.call_args_list

    def test_a_transient_error_retries_with_the_same_provider_report(self):
        first, second = self.evaluate([503, 204])
        self.assertEqual(first, second)
        self.assertEqual(first.args, (f"{ENV['EVALVE_BACKEND_URL']}/v1/evaluator-tasks/{TASK_ID}/usage",))
        self.assertEqual(first.kwargs, {"json": {"calls": [EXPECTED]}, "headers": {"Authorization": "Bearer test-task-credential"}})

    def test_an_unavailable_endpoint_does_not_change_the_verdict(self):
        self.assertEqual(len(self.evaluate([503, 503])), 2)

    def test_a_standalone_evaluator_still_returns_its_verdict(self):
        self.assertEqual(self.evaluate([], env={}), [])
