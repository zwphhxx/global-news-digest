from datetime import datetime, timedelta, timezone
import contextlib
import subprocess
import tempfile
import unittest
from backend.review_buffer import plan, read_buffer, save_buffer


def stamp(i):
    return (datetime(2026, 12, 15, tzinfo=timezone.utc) + timedelta(hours=i)).isoformat()


def lead(i):
    return dict(id=str(i), title="Weekly market preview", reviewPriority="A",
                revised=False, batchSafe=True, published=stamp(i))


class ReviewBuffer(unittest.TestCase):
    def test_quiet_day(self):
        sent, pending, wakes = [], {}, 0
        for i in range(24):
            ready, pending = plan([lead(i)], pending, sent, stamp(i))
            wakes += bool(ready)
            sent.extend(row["id"] for row in ready)
        self.assertEqual(wakes, 6)
        self.assertEqual(sent, list(map(str, range(24))))

    def test_bypass_and_recovery(self):
        _, pending = plan([lead(0)], {}, [], stamp(0))
        for change in [dict(reviewPriority="S"), dict(revised=True), dict(title="Recall alert"),
                       dict(batchSafe=False), dict(title="Explosion"), dict(title="地震")]:
            other = dict(lead(1), **change)
            self.assertEqual(plan([other], pending, [], stamp(1)), ([lead(0), other], {}))
        self.assertEqual(plan([], pending, [], stamp(3)), ([lead(0)], {}))
        self.assertEqual(plan([], pending, [], stamp(1), enabled=False), ([lead(0)], {}))
        self.assertEqual(plan([], pending, ["0"], stamp(5)), ([], {}))
        escalated = dict(lead(0), reviewPriority="S")
        self.assertEqual(plan([escalated], pending, [], stamp(1)), ([escalated], {}))

    def test_durable_ref(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as local, contextlib.chdir(local):
            subprocess.run(["git", "init", "-q"], check=True)
            subprocess.run(["git", "init", "--bare", "-q", d], check=True)
            self.assertEqual(read_buffer(d), ("", {}))
            _, pending = plan([lead(0)], {}, [], stamp(0))
            save_buffer(d, "", pending)
            parent, restored = read_buffer(d)
            self.assertEqual(restored, pending)
            save_buffer(d, parent, {})
            self.assertEqual(read_buffer(d)[1], {})
