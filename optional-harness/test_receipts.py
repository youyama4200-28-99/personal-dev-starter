"""Direct evidence and completion use the required set, not a non-empty intersection."""
import unittest
from pathlib import Path
from unittest.mock import patch

import gate
import receipts
import test_turns

REQUIRED = ["test.js", "change.js"]
STOP = {"status":"PASS", "tests":REQUIRED + ["guard-check.js"]}


def run(*commands, stop=STOP):
    session = {"commands": [], "sequence": []}
    for name, code in commands:
        if name == "edit":
            session["sequence"].append({"files":[code]})
        else:
            session["commands"].append({"cmd":name, "exit":code})
            session["sequence"].append({"cmd":name})
    return receipts.alignment(session, stop, REQUIRED)


class ReceiptsTest(unittest.TestCase):
    def test_required_set(self):
        tests = ("node test.js", 0), ("node change.js", 0)
        self.assertEqual(run(*tests)["status"], "agree")
        for incomplete in [[], [tests[0]], [tests[1]], [*tests, ("node change.js", None)],
                           [tests[0], ("node change.js", False)], [tests[0], ("python -B change.js", 0)],
                           [*tests, ("edit","APP.JS")], [*tests, ("Set-Content app.js",0)],
                           [tests[0], ("node change.js && node test.js", 0)]]:
            self.assertEqual(run(*incomplete)["status"], "unknown", incomplete)
        self.assertEqual(run(*tests, ("edit","report.md"))["status"], "agree")
        self.assertEqual(run(*tests, ("edit","fixtures/cases.json"))["status"], "unknown")
        self.assertEqual(run(*tests, ("node test.js", 1))["status"], "unresolved")
        self.assertEqual(run(*tests, stop={"tests":["test.js"]})["missing"], ["change.js"])
        self.assertEqual(gate.agreement([], {}, STOP)["status"], "unknown")

    def test_powershell_and_python(self):
        result = run((r'"C:\Program Files\PowerShell\7\pwsh.exe" -Command "node .\test.js"', 0),
                     ("pwsh -Command 'node change.js'", 0))
        self.assertEqual(result["status"], "agree")
        required = ["check.py"]
        self.assertEqual(gate.direct_name("python -B check.py", required), "check.py")
        self.assertIsNone(gate.direct_name("node check.py", required))
        self.assertIsNone(gate.direct_name("python -b check.py", required))
        self.assertTrue(gate.readonly("node test_regression.js", ["test_regression.js"]))
        self.assertFalse(gate.readonly("node not_registered.js", ["test_regression.js"]))
        self.assertFalse(gate.readonly("node test.js; node change.js", REQUIRED))
        self.assertTrue(gate.readonly("python -B Verify.py", ["Verify.py"]))
        self.assertEqual(gate.agreement(required, {"check.py":False}, {"test":"check.py"})["status"], "agree")

    def test_stdout_does_not_supply_exit_code(self):
        p = dict(tests=["test.js"],requireChange=False)
        root = Path.cwd().resolve()
        event = dict(cwd=str(root),tool_input=dict(command="node test.js"))
        for response in ["Exit code: 0", '{"exit_code":0}', {"output":"PASS"}, {"exit_code":False}]:
            self.assertIsNone(gate.direct_check(root,event | {"tool_response":response}, p))
        self.assertEqual(gate.direct_check(root,event | {"tool_response":{"exit_code":0}}, p), ("test.js",True))

    def test_cli_receipt_order(self):
        stream = [{"type":"thread.started","thread_id":"case"},{"type":"turn.started"}]
        cmd = dict(type="command_execution",id="a",command="node test.js")
        stream.append(dict(type="item.started",item=cmd))
        end = {"type":"turn.completed"}
        with self.assertRaises(ValueError):
            receipts.cli_session(stream + [end])
        stream.append(dict(type="item.completed",item=cmd | {"exit_code":0}))
        session, owner = receipts.cli_session(stream + [end])
        self.assertTrue(owner)
        self.assertEqual(receipts.alignment(session,STOP,REQUIRED)["status"], "unknown")
        session["sequence"][0]["cmd"] = "node change.js"
        with self.assertRaises(ValueError):
            receipts.alignment(session,STOP,REQUIRED)

    def test_old_turn_or_partial_receipts_cannot_complete(self):
        from pathlib import Path
        import tempfile
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root/gate.HOME).mkdir(parents=True)
        owner = gate.digest(b"test")[:24]
        digest = gate.digest(gate.pack({}))
        stamp = dict(work=digest, binding="binding", head="head")
        state = dict(policy={"tests":["test.js"],"requireChange":True})
        lease = dict(owner=owner, turn=gate.digest(b"new")[:24], phase="IDLE", generation=2, stamp=stamp)
        stream = [{"type":"thread.started","thread_id":"test"}, {"type":"turn.started","turn_id":"new"}]
        for name in REQUIRED:
            stream.append(dict(type="item.completed",item={"id":name,"type":"command_execution",
                           "command":"node "+name,"exit_code":0}))
        stream.append({"type":"turn.completed"})
        logs = [dict(event="UserPromptSubmit",generation=2,status="PASS",session=owner),
                dict(STOP,event="Stop",session=owner, generation=2,loop=True,digest=digest,
                     executed={k:digest for k in REQUIRED}),
                dict(event="pre-commit",status="PASS",digest=digest)]
        def write_logs():
            (root/gate.EVENTS).write_bytes(b"".join(map(gate.pack, logs)))
        write_logs()
        for key, result in [("validate_install",state), ("read_sealed",lease), ("stamp",stamp), ("snapshot",{})]:
            self.enterContext(patch.object(gate,key,return_value=result))
        self.assertTrue(receipts.verify(root,stream)["complete"])
        stream[3]["item"]["cwd"] = str(root/"other")
        with self.assertRaisesRegex(ValueError,"wrong test working directory"):
            receipts.verify(root,stream)
        del stream[3]["item"]["cwd"]
        stream[3]["item"]["exit_code"] = None
        self.assertFalse(receipts.verify(root,stream)["complete"])
        stream[3]["item"]["exit_code"] = 0
        stream[1]["turn_id"] = "old"
        with self.assertRaisesRegex(ValueError, "wrong CLI turn"):
            receipts.verify(root,stream)
        del stream[1]["turn_id"]
        self.assertTrue(receipts.verify(root,stream)["complete"])
        logs.insert(0,dict(logs[0],generation=1))
        write_logs()
        with self.assertRaisesRegex(ValueError, "ambiguous CLI"):
            receipts.verify(root,stream)
        logs.pop(0)
        logs[1]["executed"]["change.js"] = "old"
        write_logs()
        with self.assertRaisesRegex(ValueError, "final revision"):
            receipts.verify(root,stream)


class LiveChecks(unittest.TestCase):
    setUp = test_turns.TurnsTest.setUp
    event = test_turns.TurnsTest.event

    def test_other_directory_cannot_count_as_root(self):
        self.state["policy"].update(tests=["test.js"],requireChange=True,data=[],sources=[])
        (self.root/"nested").mkdir()
        (self.root/"nested/test.js").write_text("require('node:assert')(true)")
        for event in [
            dict(cwd=str(self.root), tool_input=dict(command="node test.js",workdir="nested")),
            dict(cwd=str(self.root/"nested"), tool_input=dict(command="node test.js")),
            dict(cwd=str(self.root), tool_input=dict(command="node test.js",cwd=str(self.root/"nested"))),
            dict(tool_input=dict(command="node test.js")),
        ]:
            with self.subTest(event=event):
                with self.assertRaisesRegex(gate.Block,"test-working-directory"):
                    gate.pre(self.root,self.state,dict(event,tool_name="Bash"))
                self.assertIsNone(gate.direct_check(self.root,dict(event,tool_response={"exit_code":0}),self.state["policy"]))

    def test_live_proof(self):
        self.state["policy"].update(tests=["test.js"],requireChange=True,data=[],sources=[])
        self.stamp["work"] = gate.digest(gate.pack(gate.hashes(self.files)))
        def verdict(*args,**kwargs):
            return dict(STOP,digest=self.stamp["work"],reason="verified")
        self.enterContext(patch.object(gate,"verdict",side_effect=verdict))
        self.enterContext(patch.object(gate,"attempt",return_value={"status":"PASS"}))
        for turn, second, expected in [("1",{},False),("2",{"exit_code":0},True)]:
            self.assertEqual(self.event(turn=turn)["status"], "PASS")
            for name, response in [("test.js",{"exit_code":0}),("change.js",second)]:
                opts = dict(session_id="session",turn_id=turn,tool_use_id=name,tool_name="Bash",cwd=str(self.root),
                            tool_input=dict(command="node "+name,workdir="."))
                for kind in ("PreToolUse","PostToolUse"):
                    result = gate.guarded(self.root, dict(hook_event_name=kind,tool_response=response,**opts))
                    self.assertEqual(result["status"],"PASS",result)
            stop = self.event("Stop",turn=turn)
            self.assertEqual(stop["complete"],expected,stop)
            self.assertEqual(stop["alignment"]["missing"], [] if expected else ["change.js"])


if __name__ == "__main__":
    unittest.main()
