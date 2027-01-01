"""Compare the registered paths and versions in two starter release manifests."""
import argparse
import json
import os
import re
import stat
import sys

MAX_BYTES = 2 * 1024 * 1024
MANIFEST = "release-manifest.json"
VERIFIER = "scripts/verify-release.py"
DIGEST = re.compile(r"[0-9a-f]{64}")
INVALID_PATH_CHARS = re.compile(r'[\\:<>"|?*]')
DEVICE_NAME = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]")


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid arguments")


def read_regular_file(path):
    if os.path.basename(path) in ("", ".", ".."):
        raise ValueError("input does not specify a file name")
    before = os.lstat(path)
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BYTES:
        raise ValueError("unexpected input type or size")

    # Where supported, prevent a stale stat from following a link or blocking on a FIFO.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_BYTES
                or not os.path.samestat(before, opened)):
            raise ValueError("input changed before opening")
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("input exceeds size limit")
    return raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def path_parts(path):
    if not path.isprintable() or INVALID_PATH_CHARS.search(path):
        raise ValueError("invalid path character")
    parts = path.split("/")
    for part in parts:
        stem = part.partition(".")[0].rstrip(" ").upper()
        if not part or part.endswith((" ", ".")) or DEVICE_NAME.fullmatch(stem):
            raise ValueError("ambiguous path component")
    return tuple(part.casefold() for part in parts)


def read_manifest(path):
    doc = json.loads(read_regular_file(path).decode("utf-8-sig"),
                     object_pairs_hook=unique_object)
    if not isinstance(doc, dict) or doc.keys() != {"version", "digest", "files"}:
        raise ValueError("unexpected manifest fields")
    version, digest, files = doc["version"], doc["digest"], doc["files"]
    if (not isinstance(version, str) or not version or not version.isprintable()
            or version != version.strip()
            or digest != "sha256-lf" or not isinstance(files, dict) or VERIFIER not in files):
        raise ValueError("unsupported manifest")

    # Include the manifest itself when checking for duplicate paths and file/directory conflicts.
    paths = [(MANIFEST,)]
    for name, value in files.items():
        if not isinstance(value, str) or not DIGEST.fullmatch(value):
            raise ValueError("invalid file digest")
        paths.append(path_parts(name))
    paths.sort()
    for previous, current in zip(paths, paths[1:]):
        if current[:len(previous)] == previous:
            raise ValueError("conflicting manifest paths")

    return version, files


def main():
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("before", metavar="OLD", help="older release-manifest.json")
    parser.add_argument("after", metavar="NEW", help="newer release-manifest.json")
    result = {"scope": "manifest-only"}
    try:
        args = parser.parse_args()
        before_version, before = read_manifest(args.before)
        after_version, after = read_manifest(args.after)
    except (OSError, ValueError, RecursionError):
        print(json.dumps(result | {"status": "invalid-input"}))
        return 2

    shared = before.keys() & after.keys()
    changed = sorted(name for name in shared if before[name] != after[name])
    different = before_version != after_version or before != after
    result.update(
        status="different" if different else "unchanged",
        beforeVersion=before_version,
        afterVersion=after_version,
        added=sorted(after.keys() - before.keys()),
        removed=sorted(before.keys() - after.keys()),
        changed=changed,
        unchangedCount=len(shared) - len(changed),
    )
    print(json.dumps(result))
    return int(different)


if __name__ == "__main__":
    sys.exit(main())
