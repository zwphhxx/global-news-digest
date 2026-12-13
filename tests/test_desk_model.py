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

    def test_false_string_is_not_approval(self):
        with self.assertRaises(ValueError):
            desk.check_shape("false", {"type": "boolean"})
