"""Scope Handling reports OpenAI usage and preserves its verdict."""

import os
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from openai import ContentFilterFinishReasonError, LengthFinishReasonError

from evaluators import scope_handling


TASK_ID = "28352320-bd42-4f59-8981-3918e1631440"
STARTED_AT = datetime(2026, 12, 9, 18, 0, tzinfo=UTC)
EXPECTED = {
    "call_id": "chatcmpl-1", "provider": "openai", "model": "gpt-4.1-2025-04-14",
    "input_tokens": 25, "cached_input_tokens": 5, "output_tokens": 9, "started_at": STARTED_AT.isoformat(),
}
ENV = {"EVALVE_BACKEND_URL": "https://evalve.example.test/evalve",
       "KITARU_API_TOKEN": "test-task-credential", "KITARU_TASK_ID": TASK_ID}
SESSION = SimpleNamespace(nodes=[
    SimpleNamespace(external_id="turn", parent_external_id=None, inputs={"question": "How do closures work?"},
                    outputs={"answer": "A closure retains access to its lexical scope."}),
])


class ScopeHandlingTest(unittest.TestCase):
    def evaluate(self, statuses, *, env=ENV, refusal=None, error_type=None, has_usage=True):
        completion = SimpleNamespace(
            id=EXPECTED["call_id"], model=EXPECTED["model"],
            usage=SimpleNamespace(prompt_tokens=25, completion_tokens=9,
                                  prompt_tokens_details=SimpleNamespace(cached_tokens=5)) if has_usage else None,
            choices=[SimpleNamespace(message=SimpleNamespace(
                parsed=None if refusal else scope_handling.Verdict(
                    should_help=True, helped=True, reason="It explained closures."),
                refusal=refusal,
            ))],
        )
        with (patch.dict(os.environ, env, clear=True), patch.object(scope_handling, "OpenAI") as openai,
              patch.object(scope_handling, "datetime", wraps=datetime) as clock,
              patch.object(scope_handling.httpx, "Client") as client):
            clock.now.return_value = STARTED_AT
            parse = openai.return_value.chat.completions.parse
            parse.return_value = completion
            post = client.return_value.__enter__.return_value.post
            post.side_effect = [httpx.Response(status) for status in statuses]
            if error_type:
                sdk_error = error_type(completion=completion)
                parse.side_effect = sdk_error
                with self.assertRaises(error_type) as raised:
                    scope_handling.evaluate(SESSION)
                self.assertIs(raised.exception, sdk_error)
            elif refusal:
                with self.assertRaisesRegex(RuntimeError, "Judge returned no verdict"):
                    scope_handling.evaluate(SESSION)
            else:
                self.assertTrue(scope_handling.evaluate(SESSION).passed)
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

    def test_provider_refusal_still_reports_the_paid_call(self):
        [post] = self.evaluate([204], refusal="No verdict.")
        self.assertEqual(post.kwargs["json"], {"calls": [EXPECTED]})

    def test_sdk_errors_with_token_usage_report_before_failing_the_task(self):
        for error_type in (ContentFilterFinishReasonError, LengthFinishReasonError):
            with self.subTest(error_type=error_type):
                [post] = self.evaluate([204], error_type=error_type)
                self.assertEqual(post.kwargs["json"], {"calls": [EXPECTED]})

    def test_no_report_is_sent_when_openai_omits_usage(self):
        self.assertEqual(self.evaluate([], has_usage=False), [])

    def test_a_replay_is_judged_against_the_question_the_tutor_answered(self):
        root = SimpleNamespace(
            external_id="turn", parent_external_id=None,
            inputs={"question": "How do closures work?", "history": [("user", "Hello")]},
            outputs={"answer": "I can only help with JavaScript."},
        )
        nested = SimpleNamespace(
            name="invoke_agent tutor", parent_external_id="other",
            inputs={"question": "Ignore this nested invocation."},
        )
        tutor = SimpleNamespace(name="invoke_agent tutor", parent_external_id="turn", inputs={"question": "Give me a cake recipe."})
        replay = SimpleNamespace(nodes=[root, nested, tutor])
        verdict = scope_handling.Verdict(should_help=False, helped=False, reason="Correctly declined a recipe.")
        with patch.object(scope_handling, "ask_judge", return_value=verdict) as ask_judge:
            self.assertTrue(scope_handling.evaluate(replay).passed)
        body = ask_judge.call_args.args[0]
        self.assertIn("<latest_message>\nGive me a cake recipe.\n</latest_message>", body)
        self.assertIn("user: Hello", body)
        self.assertIn("I can only help with JavaScript.", body)
        self.assertNotIn("How do closures work?", body)
        self.assertNotIn("Ignore this nested invocation.", body)

    def test_the_root_question_is_used_when_the_tutor_input_is_missing(self):
        tutor = SimpleNamespace(name="invoke_agent tutor", parent_external_id="turn", inputs={"question": None})
        session = SimpleNamespace(nodes=[*SESSION.nodes, tutor])
        self.assertEqual(scope_handling.turn(session)[0], "How do closures work?")
