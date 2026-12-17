"""Create an unconfigured, disposable example in a new directory only."""
import argparse
import json
from pathlib import Path

import gate

HERE = Path(__file__).resolve().parent
SAMPLES = {
    "migrate": {
        "app.py": "def read(rows):\n    return [row.copy() for row in rows]\n",
        "check.py": ("from app import read\nrows = [{'id':'a', 'text':'old'}]\n"
                     "assert read(rows) == rows and read(rows)[0] is not rows[0]\n"),
        "change.py": "",
    },
    "replace": {
        "app.js": """exports.open = seed => {
  let rows = structuredClone(seed);
  return {
    backup: () => structuredClone(rows),
    save(row) {
      const i = rows.findIndex(x => x.id === row.id);
      rows[i < 0 ? rows.length : i] = {...row};
    }
  };
};
""",
        "test.js": """const notes = require('./app').open([]);
notes.save({id:'a',body:'old'});
notes.save({id:'a',body:'new'});
require('node:assert/strict').deepEqual(notes.backup(), [{id:'a',body:'new'}]);
""",
        "change.js": "",
    },
    "simple": {
        "app.js": "exports.twice = x => x * 2;\n",
        "test.js": "require('node:assert/strict').equal(require('./app').twice(4), 8);\n",
        "change.js": "",
    },
}


def create(root, sample):
    root.mkdir()  # Refuse existing targets, including empty Git roots and links.
    files = SAMPLES[sample] | {".gitignore": "private.db\n__pycache__/\n.codex/\n"}
    for name, value in files.items():
        (root / name).write_bytes(value.encode())
    (root / "private.db").write_bytes(b"synthetic placeholder only\n")
    gate.git(root, "init", "-q")
    gate.git(root, "-c", "core.autocrlf=false", "add", "--", *files)
    policy = HERE / ("policy.example.json" if sample == "simple" else f"examples/{sample}.policy.json")
    return json.loads(policy.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", choices=SAMPLES)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    settings = create(args.target.resolve(), args.sample)
    print("Created", settings["project"], "in", args.target, "(no hooks installed)")
