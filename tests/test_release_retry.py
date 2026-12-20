from unittest import TestCase
from unittest.mock import Mock
from backend.desk_reconcile import Reconcile


class ReleaseRetry(TestCase):
    def test_only_retry_current_failed_run_once(self):
        for attempt, head, repair, job, retry in [
            (1, "abc", True, "verify", True), (1, "abc", True, "deploy", True),
            (2, "abc", True, "verify", False), (1, "def", True, "deploy", False),
            (1, "abc", False, "verify", False), (1, "abc", True, "mirror", False)
        ]:
            with self.subTest(attempt=attempt, head=head, repair=repair, job=job):
                checker = Reconcile("owner/repo", None, repair)
                checker.api = Mock(side_effect=[
                    {"sha": "abc"},
                    {"workflow_runs": [dict(id=10, status="completed", conclusion="failure", run_attempt=attempt)]},
                    {"jobs": [dict(name=job, conclusion="failure")]}, {"sha": head}])
                checker.gh = Mock()
                self.assertEqual(checker.deployment()["status"], "recovery_requested" if retry else "verify_failed")
                self.assertEqual(checker.gh.call_count, int(retry))
