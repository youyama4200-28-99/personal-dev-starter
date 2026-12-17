"""Check a single trusted Codex exec --json stream against local Stop and Git events.

Read only. Neither console text nor success claims in the assistant's answer
are evidence of a command's exit code.
"""
import argparse
import json
from pathlib import Path
import re
import sys

import gate


def shell_body(cmd):
    # Native CLI command_execution items can include the PowerShell launcher.
    match = re.fullmatch(
        r'''(?i)(?:"(?:[^"]*[\\/])?(?:pwsh|powershell)(?:\.exe)?"|(?:pwsh|powershell)(?:\.exe)?)'''
        r'''(?:\s+-(?:noprofile|noninteractive|nologo))*\s+-command\s+(.+)''',
        cmd.strip())
    if not match:
        return cmd.strip()
    text = match[1].strip()
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"" else text


def alignment(session, stop, required, policy=None):
    """Use only receipts for the last revision. A later null supersedes an earlier exit."""
    observed = {}
    commands = iter(session["commands"])
    for item in session["sequence"]:
        if "files" in item:
            if any((gate.category(policy, f) in ("source","protected","tests") if policy else
                    str(f).lower().endswith((".py", ".js", ".json"))) for f in item["files"]):
                observed.clear()
            continue
        receipt = next(commands, None)
        if not receipt or item.get("cmd") != receipt.get("cmd"):
            raise ValueError("command sequence mismatch")
        cmd = shell_body(receipt["cmd"])
        if re.match(r"(?i)^(set-content|add-content|out-file|apply_patch)\b", cmd):
            observed.clear()
        name = gate.direct_name(cmd, required)
        if name:
            code = receipt.get("exit")
            observed[name] = code == 0 if type(code) is int else None
    if next(commands, None) is not None:
        raise ValueError("extra command receipt")
    return gate.agreement(required, observed, stop)


def cli_session(events):
    session = dict(commands=[], sequence=[])
    threads = [e.get("thread_id") for e in events if e["type"] == "thread.started"]
    types = [e["type"] for e in events]
    if (len(threads) != 1 or not threads[0] or types.count("turn.started") != 1
            or types.count("turn.completed") != 1 or not types[-1] == "turn.completed"
            or "turn.failed" in types or "error" in types):
        raise ValueError("a single completed CLI turn is required")
    pending = set()
    for event in events:
        item = event.get("item", {})
        kind = item.get("type")
        if kind not in ("command_execution", "file_change"):
            continue
        if event["type"] == "item.started":
            pending.add(item["id"])
        if event["type"] != "item.completed":
            continue
        pending.discard(item["id"])
        if kind == "file_change":
            session["sequence"].append(dict(files=[x["path"] for x in item["changes"]]))
        else:
            cmd = item["command"]
            session["sequence"].append(dict(cmd=cmd))
            session["commands"].append(dict(cmd=cmd, exit=item.get("exit_code")))
    if pending:
        raise ValueError("command completion not confirmed")
    session["turn"] = next(e.get("turn_id") for e in events if e["type"]=="turn.started")
    return session, gate.digest(threads[0].encode())[:24]


def verify(root, events):
    session, owner = cli_session(events)
    state = gate.validate_install(root)
    policy = state["policy"]
    logs = [json.loads(line) for line in gate.checked(root, gate.EVENTS).read_bytes().splitlines()]
    stop_index = max(i for i, event in enumerate(logs) if event["event"] == "Stop")
    stop = logs[stop_index]
    git = next((item for item in reversed(logs[stop_index + 1:]) if item["event"] == "pre-commit"), {})
    lease = gate.read_sealed(root, gate.LEASE) or {}
    current = gate.stamp(root, state)
    if (stop.get("session") != owner or lease.get("owner") != owner or lease.get("phase") != "IDLE"
            or stop.get("generation") != lease.get("generation") or not stop.get("loop")
            or any(lease.get("stamp", {}).get(k) != current[k] for k in ("binding","head","work"))):
        raise ValueError("unrelated or stale CLI turn")
    turn = session["turn"]
    if turn:
        if gate.digest(turn.encode())[:24] != lease["turn"]:
            raise ValueError("wrong CLI turn")
    else:
        # Older CLI JSONL has no turn ID. Only an unambiguous single-use
        # session can be bound to its unique accepted generation.
        accepted = [e.get("generation") for e in logs if e["event"] == "UserPromptSubmit"
                    and e.get("session") == owner and e.get("status") in ("PASS", "NEEDS_DECISION")]
        if accepted != [stop["generation"]]:
            raise ValueError("ambiguous CLI session")
    required = gate.required_checks(policy)
    # Use explicit CLI location metadata when supplied. Older streams omit
    # this field, in which case both hook observations must bind the command.
    for event in events:
        item=event.get("item",{})
        if item.get("type")=="command_execution" and gate.direct_name(shell_body(item.get("command","")), required):
            if not gate.at_test_root(root,dict(cwd=str(root),tool_input=item)):
                raise ValueError("wrong test working directory")
    proof = alignment(session, stop, required, policy)
    if any(stop.get("executed",{}).get(k) != stop.get("digest") for k in required):
        raise ValueError("direct commands not linked to final revision")
    # Staging after Stop is expected. Re-read both revisions, not only their test names.
    digest = stop.get("digest")
    same = bool(digest and git.get("digest") == digest and all(
        gate.digest(gate.pack(gate.hashes(gate.snapshot(root, policy, where)))) == digest
        for where in ("work", "index")))
    complete = (same and stop.get("status") == git.get("status") == "PASS" and
                not stop.get("pending") and proof["status"] == "agree")
    return dict(complete=complete, alignment=proof, sameRevision=same,
                work=stop.get("status"), staged=git.get("status"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("jsonl", type=Path)
    args = parser.parse_args()
    try:
        with args.jsonl.open(encoding="utf-8-sig") as stream:
            summary = verify(args.target.resolve(), [json.loads(line) for line in stream if line.strip()])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, gate.Block):
        print("No complete, matching execution record.", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0 if summary["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
