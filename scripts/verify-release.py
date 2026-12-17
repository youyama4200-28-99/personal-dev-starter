"""Read-only comparison of a clean starter checkout or ZIP to this tag's file list."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "release-manifest.json"
VERSION = "v1.4.0"
MAX_BYTES = 2 * 1024 * 1024


def digest(data):
    # All files in this release are UTF-8 text. Git may expand newlines on checkout.
    data.decode("utf-8")
    return sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def expected_files():
    raw = (ROOT / MANIFEST).read_bytes()
    doc = json.loads(raw)
    if (doc.get("version") != VERSION or doc.get("digest") != "sha256-lf"
            or not isinstance(doc.get("files"), dict) or MANIFEST in doc["files"]
            or "scripts/verify-release.py" not in doc["files"]):
        raise ValueError("invalid reference manifest")
    return doc["files"] | {MANIFEST: digest(raw)}


def check_names(expected, names):
    extra = sorted(set(names).difference(expected))
    missing = sorted(set(expected).difference(names))
    if extra or missing or len(names) != len(set(names)):
        raise ValueError(f"unexpected file set (extra={len(extra)}, missing={missing[:4]}, "
                         f"duplicates={len(names)-len(set(names))})")


def compare(expected, path, data):
    if digest(data) != expected[path]:
        raise ValueError("content differs: " + path)


def directory(root, expected):
    if not root.is_dir():
        raise ValueError("checkout not found")
    items = []
    pending = [root]
    while pending:
        folder = pending.pop()
        for path in folder.iterdir():
            if folder == root and path.name == ".git":
                continue
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("unexpected link")
            if path.is_dir():
                pending.append(path)
            elif path.is_file() and path.stat().st_size <= MAX_BYTES:
                items.append(path.relative_to(root).as_posix())
            else:
                raise ValueError("unexpected file type or size")
    check_names(expected, items)
    for name in sorted(items):
        compare(expected, name, (root/name).read_bytes())


def archive(path, expected):
    with ZipFile(path) as z:
        items = [i for i in z.infolist() if not i.is_dir()]
        prefix = ""
        if items and all("/" in i.filename for i in items):
            prefix = items[0].filename.split("/", 1)[0] + "/"
            if prefix in ("/", "./", "../") or not all(i.filename.startswith(prefix) for i in items):
                raise ValueError("ambiguous ZIP root")
        names = [i.filename[len(prefix):] for i in items]
        check_names(expected, names)
        for name, info in zip(names, items):
            if info.file_size > MAX_BYTES or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("unexpected ZIP file type or size")
            compare(expected, name, z.read(info))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--directory", type=Path, default=ROOT, help="clean starter directory")
    group.add_argument("--zip", type=Path, help="Git archive or GitHub source ZIP")
    args = parser.parse_args()
    try:
        expected = expected_files()
        if args.zip:
            archive(args.zip, expected)
        else:
            directory(args.directory.resolve(), expected)
    except (OSError, KeyError, AttributeError, TypeError, RuntimeError, ValueError, BadZipFile) as exc:
        print("FAIL:", exc, file=sys.stderr)
        return 1
    print("PASS", VERSION, len(expected), "files including manifest (SHA-256, LF)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
