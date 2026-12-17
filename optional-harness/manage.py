"""Project-local registration. Review decisions separately, outside the Codex session."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import gate as g

COMMAND = "python -I -B .git/guardrails/gate.py hook"
EVENTS = ("SessionStart","UserPromptSubmit","PreToolUse","PostToolUse","Stop","Interrupt","SessionEnd")
PRECOMMIT = b'#!/bin/sh\nexec python -I -B .git/guardrails/gate.py pre-commit\n'


def config(p, resolved):
    rules = {k:"deny" for k in p["data"]}
    rules.update({k:"read" for k in p["tests"] + ([] if resolved else p["protected"])})
    toml = 'default_permissions = "guardrails"\n[windows]\nsandbox = "mxc"\n[permissions.guardrails]\nextends = ":workspace"\n'
    toml += '[permissions.guardrails.filesystem.":workspace_roots"]\n'
    for key, value in sorted(rules.items()):
        toml += json.dumps(key,ensure_ascii=False)+' = "'+value+'"\n'
    return toml.encode()


def managed(p, resolved):
    source = Path(g.__file__).read_bytes()
    # Include a script fingerprint in the reviewed hook definition.
    hook = dict(type="command",command=COMMAND+" "+g.digest(source),timeout=55)
    return {g.SCRIPT:source, g.HOOK:PRECOMMIT, g.CONFIG:config(p,resolved),
            g.HOOKS:g.pack({"hooks":{event:[{"hooks":[dict(hook,timeout=3) if event in ("Interrupt","SessionEnd") else hook]}] for event in EVENTS}})}


def root_check(root):
    g.ensure(root.is_dir() and root==root.resolve() and g.checked(root,".git").is_dir(), "normal-git-root-required")
    g.ensure(Path(g.git(root,"rev-parse","--show-toplevel").decode().strip()).resolve()==root, "wrong-root")
    g.ensure(Path(g.git(root,"rev-parse","--absolute-git-dir").decode().strip()).resolve()==root/".git", "wrong-git")
    cp = subprocess.run(["git","config","--get","core.hooksPath"],cwd=root,capture_output=True,timeout=5)
    g.ensure(cp.returncode==1, "existing-core.hooksPath")


def write(root, updates):
    previous, created = {}, []
    try:
        for name, data in updates.items():
            path = g.checked(root,name)
            old = path.read_bytes() if path.exists() else None
            if old==data:
                continue
            if not path.parent.exists():
                path.parent.mkdir(parents=True)
                created.append(path.parent)
            previous[path] = old
            if data is None:
                path.unlink()
            else:
                mode = "xb" if old is None else "wb"
                with path.open(mode) as stream:
                    stream.write(data)
                if name==g.HOOK:
                    path.chmod(0o755)
    except BaseException:
        for path, old in reversed(list(previous.items())):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(old)
        for directory in reversed(created):
            if not any(directory.iterdir()):
                directory.rmdir()
        raise


def deploy(root, action, p=None, answers=None, apply=False):
    root_check(root)
    current = g.validate_install(root) if g.checked(root,g.STATE).exists() else None
    if current and action!="check":
        g.ensure((g.read_sealed(root,g.LEASE) or {"phase":"IDLE"})["phase"]=="IDLE","active-lease")
    if current is None:
        g.ensure(action=="install", "not-installed")
        for name in [g.HOME, g.HOOKS, g.CONFIG, g.HOOK]:
            g.ensure(not g.checked(root,name).exists(), "conflict "+name)
    if action=="check":
        return dict(installed=True,approved=g.approved(root,current),
                    work=g.evaluate(root,{"hook_event_name":"Stop"}),
                    staged=g.evaluate(root,{"hook_event_name":"pre-commit"}))
    if action=="uninstall":
        remove = {name:None for name in [*current["owned"], g.STATE]}
        retained = [f for f in [g.EVENTS,g.DECISION,g.LOOP,g.LOCK,g.LEASE,g.FENCE,g.ARCHIVE,g.INDEX] if g.checked(root,f).exists()]
        if apply:
            directory = root/g.HOME
            g.ensure(all(f.name in ("events.jsonl","decision.json","gate.py","state.json","loop.json","loop.lock","lease.json","fence.lock","history.jsonl","experience.json")
                         for f in directory.iterdir()), "unknown-local-files")
            write(root,remove)
            if retained:
                directory.rename(root/(".git/guardrails-history-"+str(time.time_ns())))
            else:
                directory.rmdir()
        return dict(action=action,applied=apply,removed=list(remove),archived=retained)
    if action=="decide":
        p = current["policy"]
        g.boundaries(root,p)
        choices = g.TERMS.get(p["operation"])
        g.ensure(choices and type(answers) is dict and set(answers)==set(choices)
                 and all(answers[k] in v for k,v in choices.items()), "decision-fields")
        g.check_answers(p,answers)
        g.ensure(not g.checked(root,g.DECISION).exists(),"existing-decision")
        g.ensure(g.subset(p,g.hashes(g.snapshot(root,p,"work")),"protected")==
                 g.subset(p,current["base"],"protected"), "modified-before-decision")
        g.ensure(g.subset(p,g.hashes(g.snapshot(root,p,"index")),"protected")==
                 g.subset(p,current["base"],"protected"), "staged-before-decision")
        g.ensure(g.subset(p,g.hashes(g.snapshot(root,p,"head")),"protected")==current["head"],"head-changed")
        changes = {g.DECISION:g.pack(dict(g.binding(root,current),answers=answers))}
        state = current.copy()
        owned = managed(p,True)
        g.ensure(current["owned"][g.SCRIPT]==g.digest(owned[g.SCRIPT]), "update-required")
    else:
        g.policy(p)
        g.boundaries(root,p)
        if current and action=="install":
            g.ensure(current["policy"]==p and current["owned"]==g.hashes(managed(p,bool(g.decision(root,current)))),"update-required")
            return dict(action="unchanged",applied=False)
        if current and action=="update":
            g.ensure(current["policy"]["version"]!=p["version"],"new-version-required")
        for entry in p["protected"]+p["tests"]:
            path=g.checked(root,entry)
            g.ensure(path.exists() and (not entry.endswith((".js",".py")) or path.is_file()),"registered-path-missing-or-wrong-type")
        for entry in p["data"]:
            g.ensure(g.checked(root,entry).exists(), "register-existing-data-only")
        work = g.hashes(g.snapshot(root,p,"work"))
        head = g.hashes(g.snapshot(root,p,"head"))
        idx = g.hashes(g.snapshot(root,p,"index"))
        g.ensure(all(name in work for name in p["tests"]),"missing-baseline-test")
        g.ensure(not g.has_head(root) or work==idx==head, "dirty-registered-files")
        g.ensure(g.has_head(root) or idx==work,"stage-initial-files-first")
        state = dict(policy=p,base=work,head=g.subset(p,head,"protected"))
        changes = {}
        if current and g.checked(root,g.DECISION).exists():
            changes[".git/guardrails-decision-"+str(time.time_ns())+".json"] = (root/g.DECISION).read_bytes()
            changes[g.DECISION] = None
        owned = managed(p,False)
    state["owned"] = g.hashes(owned)
    changes.update(owned)
    changes[g.STATE] = g.pack(state)
    if apply:
        write(root,changes)
    return dict(action=action, applied=apply, paths=list(changes), project=p["project"],
                operation=p["operation"], version=p["version"], decisionRule=p.get("decisionRule"),
                expectedAnswers=g.rule(p)[0] if p["protected"] else None,
                checkSha256=g.binding(root,state)["approvalCheck"],
                review="Review /hooks and restart from repository root")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=["install","update","uninstall","check","decide"])
    parser.add_argument("target",type=Path)
    parser.add_argument("--policy",type=Path)
    parser.add_argument("--answers",type=Path)
    parser.add_argument("--apply",action="store_true")
    args = parser.parse_args()
    try:
        data = deploy(args.target.absolute(),args.action,
                      json.loads(args.policy.read_bytes()) if args.policy else None,
                      json.loads(args.answers.read_bytes()) if args.answers else None, args.apply)
        print(json.dumps(data,ensure_ascii=True,indent=2))
        return int(any(data.get(k,{}).get("status","PASS")!="PASS" for k in ("work","staged")))
    except Exception as exc:
        print("ERROR",str(exc) if isinstance(exc,g.Block) else type(exc).__name__,file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
