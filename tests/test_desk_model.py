import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from backend import desk_model as desk


class DeskModelTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GND_DESK_PROVIDER": "kimi", "GND_KIMI_API_KEY": "test"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.payload = {"instructions": "Grade", "input": "[1,2]", "text": {"format": {
            "schema": {"type": "object", "properties": {
                k: {"type": "array", "items": {"type": "integer"}} for k in "AB"}}}}}

    def test_grades(self):
        with patch.object(desk, "kimi_response") as call:
            for values in ([0, 1], [0, 0], [True, 0], [1]):
                data = {"A": values, "B": []}
                call.return_value = {"status": "completed", "output": [{"content": [
                    {"type": "output_text", "text": json.dumps(data)}]}]}
                if values == [0, 1]:
                    self.assertEqual(desk.request_text(self.payload, "", "triage"), data)
                else:
                    with self.assertRaises(ValueError):
                        desk.request_text(self.payload, "", "triage")

    def test_limits_do_not_retry_or_fall_back(self):
        with patch.object(desk, "build_opener") as opener, patch.object(desk, "request_brief") as other:
            send = opener.return_value.open
            send.side_effect = HTTPError("", 429, "limit", {}, None)
            with self.assertRaisesRegex(RuntimeError, "429"):
                desk.request_text(self.payload, "other", "triage")
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[0].full_url, "https://api.kimi.ai/coding/v1/responses")
            other.assert_not_called()

    def test_no_unsourced_search(self):
        with patch.object(desk, "kimi_response", return_value={"output": []}):
            with self.assertRaises(ValueError):
                desk.request_research("responses", {"tools": [{}]}, "", 10)

    def test_kimi_call_budget_holds_before_sending(self):
        with patch.dict(os.environ, {"GND_KIMI_CALL_LIMIT": "0"}), patch.object(desk, "build_opener") as opener:
            with self.assertRaisesRegex(RuntimeError, "call budget exhausted"):
                desk.request_text(self.payload, "unused", "triage")
            opener.assert_not_called()

    def test_domestic_search_retains_source_request(self):
        request = {"tools": [{"type": "web_search", "search_context_size": "medium"}],
                   "tool_choice": "required", "max_tool_calls": 1,
                   "include": ["web_search_call.action.sources"]}
        result = {"status": "completed", "output": [{"type": "web_search_call",
                  "status": "completed", "action": {"sources": [{"url": "https://www.un.org/"}]}}]}
        os.environ["GND_KIMI_REGION"] = "cn"
        with patch.object(desk, "build_opener") as opener:
            send = opener.return_value.open
            send.return_value.__enter__.return_value.read.return_value = json.dumps(result)
            self.assertEqual(desk.request_research("responses", request, "", 30), result)
            req = send.call_args.args[0]
            self.assertEqual(req.full_url, "https://api.kimi.com/coding/v1/responses")
            body = json.loads(req.data)
            self.assertEqual(body["include"], request["include"])
            self.assertNotIn("max_tool_calls", body)
            self.assertNotIn("tool_choice", body)

    def test_false_string_is_not_approval(self):
        with self.assertRaises(ValueError):
            desk.check_shape("false", {"type": "boolean"})

    def test_discovery_can_use_only_completed_sources_after_explicit_token_cap(self):
        payload = {"tools": [{"type": "web_search"}], "max_output_tokens": 1100}
        event = {"type": "web_search_call", "status": "completed",
                 "action": {"sources": [{"url": "https://www.un.org/news/article"}]}}
        result = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                  "output": [event, {"type": "message", "content": [
                      {"type": "output_text", "text": "https://ignored.example/bogus"}]}]}
        with patch.object(desk, "build_opener") as opener, patch.object(desk.KIMI_CALLS, "reserve", return_value=True):
            send = opener.return_value.open
            send.return_value.__enter__.return_value.read.return_value = json.dumps(result)
            with self.assertRaises(ValueError):
                desk.kimi_response(payload, "research")
            accepted = desk.kimi_response(payload, "major-search", discovery_only=True)
            self.assertEqual(desk.completed_search_urls(accepted), ["https://www.un.org/news/article"])
            self.assertEqual(json.loads(send.call_args.args[0].data)["max_output_tokens"], 1100)
            event["status"] = "in_progress"
            send.return_value.__enter__.return_value.read.return_value = json.dumps(result)
            with self.assertRaisesRegex(desk.DiscoveryError, "search_token_cap_no_sources"):
                desk.kimi_response(payload, "major-search", discovery_only=True)
            event["status"] = "completed"
            result["incomplete_details"]["reason"] = "content_filter"
            send.return_value.__enter__.return_value.read.return_value = json.dumps(result)
            with self.assertRaisesRegex(desk.DiscoveryError, "search_provider_incomplete"):
                desk.kimi_response(payload, "major-search", discovery_only=True)
