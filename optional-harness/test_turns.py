"""Exercise the lease and loop ledger without launching Codex or MXC."""
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gate
import demo
import manage
import os


class CountingTest(unittest.TestCase):
    def setUp(self):
        self.row = gate.fresh("owner", 5, "0", "version")

    def check(self, revision, probe="timeout", remaining=6):
        result = dict(status="RETRY", evidence=dict(cause="route",probe=probe,remaining=remaining))
        return gate.advance(self.row, str(revision), result)

    def test_initial_and_repeated_checks_are_free(self):
        for i in range(3):
            for _ in range(2):
                self.assertEqual(self.check(i), "RETRY")
                self.assertEqual((self.row["tries"], self.row["streak"]), (i, i))
        self.assertEqual(self.check(3), "STALLED")
        self.assertEqual(self.row["tries"], 3)
        self.assertEqual(self.check(4), "STALLED")

    def test_improvement_and_new_evidence(self):
        self.check(0)
        self.check(1)
        self.check(2, probe="other")
        self.assertEqual(self.row["streak"], 0)
        self.check(1, probe="other")
        self.assertEqual((self.row["tries"], self.row["streak"]), (3, 1))
        self.check(4, remaining=2)
        self.assertEqual(self.row["streak"], 0)
        self.assertEqual(self.check(5, remaining=1), "LIMIT_REACHED")

    def test_success_wins_at_limit(self):
        for i in range(5):
            self.check(i, remaining=6-i)
        self.assertEqual(gate.advance(self.row, "5", {"status":"PASS"}), "PASS")
        self.assertEqual(self.row["tries"], 5)

    def test_unknown_cause_does_not_imply_stall(self):
        for i in range(5):
            self.assertEqual(gate.advance(self.row, str(i), {"status":"RETRY"}), "RETRY")
        self.assertEqual(self.row["streak"], 0)


class TurnsTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder).resolve()
        (self.root / gate.HOME).mkdir(parents=True)
        self.files = {"app.py": b"print('synthetic')\n"}
        self.state = {
            "base": gate.hashes(self.files),
            "owned": {gate.SCRIPT: "test"},
            "policy": {"mode": "integrated", "operation": "none",
                       "protected": [], "tests": [], "requireChange": False},
        }
        self.issuer = {"pid": 123, "birth": 456, "image": "synthetic"}
        self.stamp = {"work": "unchanged"}
        for name, implementation in {
            "locked": lambda *_: nullcontext(),
            "validate_install": lambda *_: self.state,
            "boundaries": lambda *_: None,
            "snapshot": lambda *_: self.files,
            "issuer": lambda: self.issuer,
            "stamp": lambda *_: self.stamp,
            "inspect": lambda *_: {"reason": "verified"},
        }.items():
            self.enterContext(patch.object(gate, name, implementation))
        self.life = self.enterContext(patch.object(gate, "life", return_value="ACTIVE"))

    def event(self, name="UserPromptSubmit", turn="turn-1", session="session",
              prompt="$development-loop 最大2回 修正"):
        return gate.guarded(self.root, {
            "hook_event_name": name, "session_id": session,
            "turn_id": turn, "prompt": prompt,
        })

    def ledger(self):
        return json.loads((self.root / gate.LOOP).read_bytes())

    def terminal(self, status="LIMIT_REACHED"):
        self.assertEqual(self.event()["status"], "PASS")
        row = self.ledger()
        row.update(terminal=status, tries=2)
        gate.persist(self.root, row)
        result = {"status": "RETRY", "reason": "test-failed synthetic",
                  "digest": row["last"]}
        with patch.object(gate, "verdict", return_value=result):
            self.assertEqual(self.event("Stop")["status"], status)
        self.assertEqual(gate.read_sealed(self.root, gate.LEASE)["phase"], "IDLE")

    def test_new_turn_in_same_session_starts_fresh_after_terminal(self):
        self.terminal()
        result = self.event(turn="turn-2", prompt="独立した修正")
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["loop"])
        row = self.ledger()
        self.assertFalse(row["loop"])
        self.assertEqual((row["tries"], row["terminal"], row["limit"]), (0, None, 5))

    def test_same_session_can_start_after_stall(self):
        self.terminal("STALLED")
        self.assertTrue(self.event(turn="turn-2", prompt="$development-loop 最大4回 別件")["loop"])
        row = self.ledger()
        self.assertEqual((row["tries"], row["terminal"], row["limit"]), (0, None, 4))

    def test_same_session_can_start_after_error(self):
        self.terminal("ERROR")
        self.assertFalse(self.event(turn="turn-2", prompt="別件")["loop"])
        self.assertIsNone(self.ledger()["terminal"])

    def test_retry_continues_once_without_resetting_budget(self):
        self.assertTrue(self.event()["loop"])
        event = dict(hook_event_name="Stop", session_id="session", turn_id="turn-1", stop_hook_active=False)
        def fail(*args, **kwargs):
            return dict(status="RETRY",reason="missing-test",failure="implementation",digest="changed")
        with patch.object(gate,"verdict",side_effect=fail):
            first = gate.guarded(self.root,event)
            self.assertEqual(gate.response(event,first).get("decision"),"block")
            self.assertEqual(first["tries"],1)
            self.assertTrue(self.ledger()["active"])
            self.assertEqual(gate.read_sealed(self.root,gate.LEASE)["phase"],"ACTIVE")
            self.assertEqual(self.event(turn="turn-2")["reason"], "CONFLICT")
            second = gate.guarded(self.root,event)
            self.assertNotIn("decision",gate.response(event,second))
            self.assertEqual(second["tries"],1)
            self.assertFalse(self.ledger()["active"])
            self.assertEqual(gate.read_sealed(self.root,gate.LEASE)["phase"],"IDLE")

    def test_no_continuation_when_already_active_or_pending(self):
        for active,pending in [(True,False),(False,True)]:
            turn = "turn-"+str(active)
            self.assertTrue(self.event(turn=turn)["loop"])
            event = dict(hook_event_name="Stop", session_id="session", turn_id=turn, stop_hook_active=active)
            result = dict(status="RETRY",reason="missing-test",pending=pending,
                          failure="implementation",digest="changed")
            with patch.object(gate,"verdict",return_value=result):
                stop = gate.guarded(self.root,event)
            self.assertNotIn("decision",gate.response(event,stop))
            self.assertEqual(gate.read_sealed(self.root,gate.LEASE)["phase"],"IDLE")

    def test_active_turn_and_replayed_turn_cannot_reset_state(self):
        self.assertEqual(self.event()["status"], "PASS")
        before = self.ledger()
        self.assertEqual(self.event()["reason"], "stale-turn")
        self.assertEqual(self.event(turn="turn-2")["reason"], "CONFLICT")
        self.assertEqual(self.ledger(), before)
        result = {"status": "PASS", "reason": "verified", "digest": before["last"]}
        with patch.object(gate, "verdict", return_value=result):
            self.assertEqual(self.event("Stop")["status"], "PASS")
        after = self.ledger()
        self.assertEqual(self.event()["reason"], "stale-turn")
        self.assertEqual(self.ledger(), after)

    def test_verified_resume_keeps_ledger_and_requires_exact_first_line(self):
        self.assertTrue(self.event()["loop"])
        before = self.ledger()
        before.update(tries=1, cache={"stale": {}}, prior={"stale": {}})
        gate.persist(self.root, before)
        self.assertEqual(self.event("SessionEnd")["status"], "PASS")
        lease = gate.read_sealed(self.root, gate.LEASE)
        gate.save_lease(self.root, lease)
        self.life.return_value = "ENDED"
        result = self.event(turn="turn-2", session="next",
                            prompt="前回の作業を続行\n$development-loop 最大99回 残件を検査")
        self.assertTrue(result["resumed"])
        self.assertTrue(result["loop"])
        after = self.ledger()
        self.assertEqual((after["tries"], after["limit"]), (1, 2))
        self.assertEqual((after["cache"], after["prior"]), ({}, {}))

        self.assertEqual(self.event("SessionEnd", turn="turn-2", session="next")["status"], "PASS")
        result = self.event(turn="turn-3", session="third",
                            prompt="前回の作業を続行しない\n$development-loop 最大3回 新規作業")
        self.assertFalse(result["resumed"])
        self.assertEqual((self.ledger()["tries"], self.ledger()["limit"]), (0, 3))

    def test_no_change_recovery_keeps_authorized_edits_available(self):
        self.assertEqual(self.event()["status"], "PASS")
        self.event("SessionEnd")
        self.life.return_value = "ENDED"
        with patch.object(gate, "inspect", return_value={"reason": "no-change"}), \
             patch.object(gate, "attempt", return_value={"status": "PASS"}):
            result = self.event(turn="turn-2", session="next", prompt="新規作業")
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["resumed"])
        self.assertEqual((result["check"], result["fixed"]), ("no-change", "PASS"))
        self.assertIn("許可された対象は編集できます。", result["context"])
        self.assertIn("今回の依頼の範囲で進めてください。", result["context"])


@unittest.skipUnless(os.name == "nt", "Windows file locking")
class InstalledTurnsTest(unittest.TestCase):
    def test_limited_to_first_turn(self):
        for explicit in [False, True]:
            with self.subTest(explicit=explicit), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve() / "case"
                policy = demo.create(root, "simple")
                manage.deploy(root, "install", policy, apply=True)

                def fire(event, turn, **kwargs):
                    return gate.guarded(root, dict(hook_event_name=event, session_id="same",
                                                   turn_id=turn, **kwargs))

                patch_call = dict(tool_name="apply_patch", tool_use_id="edit",
                                  tool_input={"command":"*** Begin Patch\n*** Update File: app.js\n*** End Patch"})
                self.assertTrue(fire("UserPromptSubmit", "a", prompt="$development-loop 最大1回")["loop"])
                self.assertEqual(fire("PreToolUse", "a", **patch_call)["status"], "PASS")
                with (root/"app.js").open("ab") as f:
                    f.write(b"exports.triple = x => 3*x;\n")
                self.assertEqual(fire("PostToolUse", "a", **patch_call)["status"], "PASS")
                stop = fire("Stop", "a")
                self.assertEqual((stop["status"], stop["tries"]), ("LIMIT_REACHED", 1))
                self.assertEqual(fire("UserPromptSubmit", "a", prompt="replay")["reason"], "stale-turn")
                prompt = "$development-loop 最大4回 別件" if explicit else "独立した変更"
                self.assertEqual(fire("UserPromptSubmit", "b", prompt=prompt)["loop"], explicit)
                row = json.loads((root/gate.LOOP).read_bytes())
                self.assertEqual((row["tries"], row["limit"]), (0, 4 if explicit else 5))
                self.assertEqual(fire("PreToolUse", "b", **patch_call)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
