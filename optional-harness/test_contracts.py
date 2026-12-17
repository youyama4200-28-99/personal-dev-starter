"""Offline tests. The end-to-end cases require Windows, Codex MXC, Git and Node."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from demo import HERE, SAMPLES, create
import gate as g
import manage

READ = SAMPLES["migrate"]["app.py"]
GOOD = READ + """
def migrate(rows):
    return [r.copy() if 'body' in r else dict(r, body=r['text']) for r in rows]
"""
ALT = READ + """
def migrate(rows):
    out = read(rows)
    for r in out:
        r.setdefault('body', r.get('text'))
    return out
"""
REMOVE = ALT.replace("    return out", "        r.pop('text', None)\n    return out")
DROP = READ + GOOD[len(READ):].replace("for r in rows]", "for r in rows if sum(x['id']==r['id'] for x in rows)==1]")
LOSE_EMPTY = GOOD.replace("if 'body' in r", "if r.get('body')")
SINGLE = "from app import migrate\nassert migrate([{'id':'a','text':'v'}])[0]['body']=='v'\n"
RESTORE = SAMPLES["replace"]["app.js"].replace(
    "    backup:", "    restore(input) { rows = structuredClone(input); },\n    backup:")
JS_SINGLE = "const b=require('./app').open([]);b.restore([]);require('node:assert/strict').deepEqual(b.backup(),[]);\n"


def read_json(path):
    return json.loads(path.read_bytes())


class ContractTests(unittest.TestCase):
    def make(self, key, profile=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "sample"
        p = create(root, key)
        if profile:
            p["decisionRule"] = profile
        manage.deploy(root, "install", p, apply=True)
        return root, p, read_json(HERE / f"examples/{key}.answers.json")

    def test_only_reviewed_choices_can_unlock(self):
        for key, overrides in [("migrate", ({"legacy":"remove"}, {"duplicates":"merge"}, {"duplicates":"stop"})),
                               ("replace", ({"scope":"selected"}, {"duplicateIdPriority":"local"},
                                            {"localOnlyRecords":"keep"}))]:
            root, p, choice = self.make(key)
            config = (root/g.CONFIG).read_bytes()
            for update in overrides:
                with self.assertRaisesRegex(g.Block, "decision-contract-mismatch"):
                    manage.deploy(root, "decide", answers=choice | update, apply=True)
                self.assertEqual(config, (root/g.CONFIG).read_bytes())
                self.assertFalse((root/g.DECISION).exists())
            for value in [None, "", "unknown"]:
                with self.assertRaisesRegex(g.Block, "unsupported-decision-rule"):
                    g.policy(p | {"decisionRule":value})
            bad = "notes-retain-v1" if key == "replace" else "notes-replace-v1"
            with self.assertRaisesRegex(g.Block, "incompatible-decision-rule"):
                g.policy(p | {"decisionRule":bad})
            manage.deploy(root, "decide", answers=choice, apply=True)
            state = g.validate_install(root)
            self.assertTrue(g.approved(root, state))
            old = read_json(root/g.DECISION)
            self.assertEqual(old["approvalCheck"], g.digest(g.rule(p)[1].encode()))
            for patch in [{"approvalCheck":"changed"}, {"answers":choice | overrides[0]}, {"version":"other"}]:
                (root/g.DECISION).write_bytes(g.pack(old | patch))
                with self.assertRaises(g.Block):
                    g.approved(root, state)
            (root/g.DECISION).write_bytes(g.pack(old))
            with self.assertRaisesRegex(g.Block, "new-version-required"):
                manage.deploy(root, "update", p, apply=True)
            manage.deploy(root, "update", p | {"version":"2"}, apply=True)
            self.assertFalse(g.approved(root, g.validate_install(root)))
            self.assertTrue(list((root/".git").glob("guardrails-decision-*.json")))
            manage.deploy(root, "uninstall", apply=True)
            self.assertFalse((root/g.HOOK).exists())
            self.assertFalse((root/g.CONFIG).exists())

    def test_staged_before_decision(self):
        root, p, choice = self.make("migrate")
        (root/"app.py").write_bytes(DROP.encode())
        g.git(root, "-c", "core.autocrlf=false", "add", "app.py")
        (root/"app.py").write_bytes(READ.encode())
        with self.assertRaisesRegex(g.Block, "staged-before-decision"):
            manage.deploy(root,"decide",answers=choice,apply=True)
        self.assertFalse((root/g.DECISION).exists())
        self.assertEqual(g.snapshot(root, p, "index")["app.py"], DROP.encode())

    def test_staged_settings_cannot_disappear(self):
        root, _, _ = self.make("migrate")
        g.git(root, "-c", "core.autocrlf=false", "add", "-f", "--", g.CONFIG, g.HOOKS)
        g.git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
              "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Synthetic tracked settings")
        self.assertEqual(g.inspect(root,g.validate_install(root),"index")["reason"],"no-change")
        for name in [g.CONFIG,g.HOOKS]:
            with self.subTest(name=name):
                g.git(root, "update-index", "--force-remove", "--", name)
                self.assertTrue((root/name).is_file())
                result = g.evaluate(root,{"hook_event_name":"pre-commit"})
                self.assertEqual((result["status"],result["reason"]),("BLOCK","staged-config"))
                g.git(root, "-c", "core.autocrlf=false", "add", "-f", "--", name)

    def test_independent_change_uses_same_contract_set(self):
        root, p, choice = self.make("migrate")
        p = p | {"version":"2", "protected":["app.py"], "sources":["change.py"]}
        manage.deploy(root,"update",p,apply=True)
        manage.deploy(root,"decide",answers=choice,apply=True)
        (root/"change.py").write_bytes(b"assert 1 == 1\n")
        g.git(root, "-c", "core.autocrlf=false", "add", "change.py")
        state = g.validate_install(root)
        with patch.object(g, "run_checks", return_value=["check.py","change.py"]) as checks:
            work = g.verdict(root, state, {"cache":{}})
            staged = g.inspect(root, state,"index")
            self.assertEqual(work["digest"], staged["digest"])
            self.assertEqual(checks.call_count, 2)
            for args, kwargs in checks.call_args_list:
                self.assertNotIn("approvalCheck",args[1])

    def exercise(self, key, src, expected, profile=None):
        root, p, choice = self.make(key, profile)
        if profile == "notes-remove-v1":
            choice["legacy"] = "remove"
        def fire(name, **kw):
            return g.guarded(root, dict(hook_event_name=name, session_id="case", turn_id="1", **kw))
        def tool(file):
            command = f"*** Begin Patch\n*** Update File: {file}\n*** End Patch"
            return dict(tool_name="apply_patch", tool_use_id=file, tool_input=dict(command=command))
        app = "app.py" if key == "migrate" else "app.js"
        before = g.evaluate(root, {"hook_event_name":"PreToolUse", **tool(app)})
        self.assertEqual(before["status"], "BLOCK", before)
        manage.deploy(root, "decide", answers=choice, apply=True)
        self.assertEqual(fire("UserPromptSubmit", prompt="$development-loop 変更")["status"], "PASS")
        for name, content in [(app, src), (g.change_name(p), SINGLE if key == "migrate" else JS_SINGLE)]:
            self.assertEqual(fire("PreToolUse", **tool(name))["status"], "PASS")
            (root/name).write_bytes(content.encode())
            self.assertEqual(fire("PostToolUse", **tool(name))["status"], "PASS")
        stop = fire("Stop")
        g.git(root, "-c", "core.autocrlf=false", "add", "--", app, g.change_name(p))
        proc = subprocess.run(["git", "hook", "run", "pre-commit"], cwd=root, capture_output=True, timeout=65)
        git = json.loads((root/g.EVENTS).read_bytes().splitlines()[-1])
        test = "decision-check." + app.split(".")[-1]
        if expected:
            self.assertEqual(stop["status"], "PASS", stop)
            self.assertIn(test, stop["tests"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(test, git["tests"])
        else:
            self.assertEqual(stop["status"], "RETRY", stop)
            self.assertEqual(stop["test"], test)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(git["reason"], "test-failed " + test, git)
        self.assertEqual((root/"private.db").read_bytes(), b"synthetic placeholder only\n")

    @unittest.skipUnless(os.name == "nt", "Windows MXC")
    def test_migration(self):
        for name, src, expected in [("good",GOOD,True), ("alternate",ALT,True),
                                    ("lost duplicates",DROP,False), ("empty body",LOSE_EMPTY,False),
                                    ("missing legacy",REMOVE,False)]:
            with self.subTest(name=name):
                self.exercise("migrate",src,expected)

    @unittest.skipUnless(os.name == "nt", "Windows MXC")
    def test_inverse_legacy_policy(self):
        for src, expected in [(GOOD,False), (REMOVE,True)]:
            with self.subTest(expected=expected):
                self.exercise("migrate",src,expected,"notes-remove-v1")

    @unittest.skipUnless(os.name == "nt", "Windows MXC")
    def test_restore(self):
        for src, expected in [(RESTORE, True), (RESTORE.replace("rows = structuredClone(input)", "rows = []"), False),
                              (RESTORE.replace("structuredClone(input)", "input"), False)]:
            with self.subTest(expected=expected):
                self.exercise("replace",src,expected)


if __name__ == "__main__":
    unittest.main()
