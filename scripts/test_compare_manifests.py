"""Exercise the manifest comparison through its command-line entry point."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("compare-manifests.py")
VERIFIER = "scripts/verify-release.py"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
LIMIT = 2 * 1024 * 1024

WATCH_OPEN = """
import os
import runpy
import sys

watched = os.path.abspath(sys.argv[1])
def reject_open(event, args):
    if event == "open" and not isinstance(args[0], int):
        if os.path.abspath(os.fsdecode(args[0])) == watched:
            os._exit(99)

sys.addaudithook(reject_open)
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def manifest(version="v1.4.0", **files):
    return {"version": version, "digest": "sha256-lf", "files": {VERIFIER: DIGEST_A, **files}}


class CompareManifestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.before = self.root / "old manifest.json"
        self.after = self.root / "new manifest.json"
        self.write(self.before, manifest())
        self.write(self.after, manifest())

    @staticmethod
    def write(path, doc):
        path.write_bytes(json.dumps(doc).encode("utf-8"))

    def assert_cli(self, args, code, expected, *, watch=None):
        invocation = [str(SCRIPT)]
        if watch is not None:
            invocation = ["-c", WATCH_OPEN, str(watch), str(SCRIPT)]
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", *invocation, *map(str, args)],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
        )
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        self.assertEqual(proc.stderr, "")
        self.assertEqual(json.loads(proc.stdout), {"scope": "manifest-only", **expected})

    def assert_invalid(self, *args):
        self.assert_cli(args, 2, {"status": "invalid-input"})

    def test_ignores_formatting_and_key_order_on_the_shipped_manifest(self):
        shipped = SCRIPT.parents[1] / "release-manifest.json"
        doc = json.loads(shipped.read_bytes())
        reordered = {key: doc[key] for key in reversed(doc)}
        reordered["files"] = {key: doc["files"][key] for key in reversed(doc["files"])}
        formatted = json.dumps(reordered, indent=2).replace("\n", "\r\n") + "\r\n"
        self.after.write_bytes(formatted.encode("utf-8-sig"))
        self.assert_cli((shipped, self.after), 0, {
            "status": "unchanged", "beforeVersion": doc["version"], "afterVersion": doc["version"],
            "added": [], "removed": [], "changed": [], "unchangedCount": len(doc["files"]),
        })

    def test_compares_same_version_and_reverses_additions_and_removals(self):
        self.write(self.before, manifest(**{
            "z-old.txt": DIGEST_B, "z-change.txt": DIGEST_A, "a-old.txt": DIGEST_A,
            "a-change.txt": DIGEST_B, "README.md": DIGEST_A,
        }))
        self.write(self.after, manifest(**{
            "z-new.txt": DIGEST_B, "a-change.txt": DIGEST_A, "a-new.txt": DIGEST_A,
            "z-change.txt": DIGEST_B, "README.md": DIGEST_A,
        }))
        expected = {
            "status": "different", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.0",
            "added": ["a-new.txt", "z-new.txt"], "removed": ["a-old.txt", "z-old.txt"],
            "changed": ["a-change.txt", "z-change.txt"], "unchangedCount": 2,
        }
        self.assert_cli((self.before, self.after), 1, expected)
        self.assert_cli((self.after, self.before), 1, expected | {
            "added": expected["removed"], "removed": expected["added"],
        })

    def test_reports_a_version_only_change(self):
        self.write(self.after, manifest("v1.4.1-rc.1"))
        self.assert_cli((self.before, self.after), 1, {
            "status": "different", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.1-rc.1",
            "added": [], "removed": [], "changed": [], "unchangedCount": 1,
        })

    def test_reports_an_addition_or_removal_as_the_only_change(self):
        self.write(self.after, manifest(**{"new.txt": DIGEST_A}))
        expected = {
            "status": "different", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.0",
            "added": ["new.txt"], "removed": [], "changed": [], "unchangedCount": 1,
        }
        self.assert_cli((self.before, self.after), 1, expected)
        self.assert_cli((self.after, self.before), 1, expected | {
            "added": [], "removed": ["new.txt"],
        })

    def test_compares_registered_names_without_reading_or_writing_their_files(self):
        target = self.root / "既存.txt"
        target.write_bytes(b"existing content")
        self.write(self.before, manifest(**{target.name: DIGEST_A, "missing.txt": DIGEST_A}))
        self.write(self.after, manifest(**{target.name: DIGEST_B, "missing.txt": DIGEST_A}))
        snapshot = {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                    for path in self.root.iterdir()}
        self.assert_cli((self.before.name, self.after.name), 1, {
            "status": "different", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.0",
            "added": [], "removed": [], "changed": [target.name], "unchangedCount": 2,
        }, watch=target)
        self.assertEqual({path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                          for path in self.root.iterdir()}, snapshot)

    def test_checks_the_exact_size_limit(self):
        raw = self.after.read_bytes()
        self.after.write_bytes(raw + b" " * (LIMIT - len(raw)))
        self.assert_cli((self.before, self.after), 0, {
            "status": "unchanged", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.0",
            "added": [], "removed": [], "changed": [], "unchangedCount": 1,
        })
        with self.after.open("ab") as file:
            file.write(b" ")
        self.assert_invalid(self.before, self.after)

    def test_rejects_malformed_json_without_echoing_input(self):
        raw = self.after.read_bytes()
        duplicate_version = b'{"\\u0076ersion":"unexpected value",' + raw[1:]
        duplicate_path = raw[:-2] + b',"scripts/verify-release.py":"' + DIGEST_B.encode() + b'"}}'
        deep_list = b"[" * 4000 + b"0" + b"]" * 4000
        for invalid in (b"\xff", raw.decode().encode("utf-16"), b"{unclosed", deep_list,
                        b"null", b"[]", duplicate_version, duplicate_path):
            with self.subTest(invalid=invalid[:90]):
                self.after.write_bytes(invalid)
                self.assert_invalid(self.before, self.after)

    def test_rejects_unsupported_manifest_fields_and_hashes(self):
        for doc in (manifest(""), manifest(" v1.4.0"), manifest("v1.4.0\n"),
                    manifest(7), manifest() | {"digest": "sha256"},
                    manifest() | {"future": True}, manifest() | {"files": []},
                    manifest() | {"files": {}}, manifest(note=DIGEST_A.upper()),
                    manifest(note=DIGEST_A[:-1]), manifest(note=DIGEST_A + "a"),
                    manifest(note=DIGEST_A + "\n"), manifest(note=None)):
            with self.subTest(doc=doc):
                self.write(self.after, doc)
                self.assert_invalid(self.before, self.after)

    def test_rejects_ambiguous_registered_paths(self):
        for name in ("", "/file", "C:file", "a\\file", "a//file", "./file", "../file",
                     "a/./file", "a/../file", "a/file/", "a/file.", "a/file ", "a/AUX.txt",
                     "a/LPT².txt", "a/file\0", "a/file\n", "a/\ud800", "a/b:c", "a/b?c",
                     "release-manifest.json", "RELEASE-MANIFEST.JSON", "release-manifest.json/file",
                     "SCRIPTS/VERIFY-RELEASE.PY", "scripts", "scripts/verify-release.py/file"):
            with self.subTest(name=name):
                self.write(self.after, manifest(**{name: DIGEST_A}))
                self.assert_invalid(self.before, self.after)

    def test_rejects_missing_directory_and_file_with_final_separator(self):
        self.assert_invalid(self.root / "missing input.json", self.after)
        self.assert_invalid(self.before, self.root)
        for tail in ("", ".", ".."):
            self.assert_invalid(self.before, str(self.after) + os.sep + tail)

    def test_rejects_final_symlink(self):
        link = self.root / "input link.json"
        try:
            link.symlink_to(self.after)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        self.assert_invalid(self.before, link)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO creation unavailable")
    def test_rejects_fifo_input_and_does_not_open_a_registered_fifo(self):
        pipe = self.root / "pipe"
        os.mkfifo(pipe)
        self.assert_invalid(self.before, pipe)
        self.write(self.before, manifest(pipe=DIGEST_A))
        self.write(self.after, manifest(pipe=DIGEST_A))
        self.assert_cli((self.before, self.after), 0, {
            "status": "unchanged", "beforeVersion": "v1.4.0", "afterVersion": "v1.4.0",
            "added": [], "removed": [], "changed": [], "unchangedCount": 2,
        })

    def test_rejects_cli_errors_without_echoing_arguments(self):
        self.assert_invalid(self.before)
        self.assert_invalid(self.before, self.after, "--unknown-option")


if __name__ == "__main__":
    unittest.main()
