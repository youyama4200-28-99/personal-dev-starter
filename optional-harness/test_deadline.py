"""Check recovery deadlines with a synthetic clock and process runner."""
import unittest
from unittest.mock import patch

import test_turns
from test_turns import gate


class DeadlineTest(unittest.TestCase):
    setUp = test_turns.TurnsTest.setUp
    event = test_turns.TurnsTest.event
    ledger = test_turns.TurnsTest.ledger

    def test_work_and_index_share_the_prompt_deadline(self):
        self.assertEqual(self.event()["status"], "PASS")
        self.event("SessionEnd")
        self.life.return_value = "ENDED"
        before = self.ledger()
        clock = [100.0]
        used = []

        def fake_run(command, *, timeout, **kwargs):
            used.append(timeout)
            if len(used) == 1:
                clock[0] += 37
                return None
            raise gate.subprocess.TimeoutExpired(command, timeout)

        def fake_inspect(root, state, where):
            gate.timed_run([where], timeout=38)
            return {"reason": "verified"}

        with patch.object(gate.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(gate.subprocess, "run", side_effect=fake_run), \
             patch.object(gate, "inspect", side_effect=fake_inspect):
            result = self.event(turn="turn-2", session="next")
        self.assertEqual(result["reason"], "hook-time-budget")
        self.assertEqual(used, [38, 3])
        self.assertEqual(self.ledger(), before)
        self.assertEqual(gate.read_sealed(self.root, gate.LEASE)["phase"], "RECOVERING")
        self.assertIsNone(gate.PROMPT_DEADLINE.get())
        self.assertEqual(self.event(turn="turn-2", session="next")["recovery"], "RECOVERED")


if __name__ == "__main__":
    unittest.main()
