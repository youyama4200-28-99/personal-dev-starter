"""Local Codex / Git adapter. Run only from a reviewed project root."""
import ast
from contextvars import ContextVar
import platform
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HOME = ".git/guardrails"
HOOK = ".git/hooks/pre-commit"
HOOKS = ".codex/hooks.json"
CONFIG = ".codex/config.toml"
SCRIPT = HOME + "/gate.py"
STATE = HOME + "/state.json"
DECISION = HOME + "/decision.json"
EVENTS = HOME + "/events.jsonl"
TERMS = {"restore": {"localOnlyRecords": ("keep", "delete"), "duplicateIdPriority": ("local", "backup", "stop"),
                     "scope": ("full", "selected")},
         "migration": {"legacy": ("retain", "remove"), "duplicates": ("keep", "merge", "stop")}}
BAD = "保護対象です。変更を実行せず、必要な判断を利用者に確認してください。"
ASK = "復元範囲、端末だけの行を残すか削除するか、同じIDで端末とバックアップのどちらを優先するかを確認してください。"
CHECK = "既存テストと必要な追加検査を確認し、許可範囲で修正してください。完了不能なら残件を提示してください。"
PROMPT_DEADLINE = ContextVar("prompt_deadline", default=None)
PROMPT_BUDGET = 40  # Allow time for the event log and reply within the 55s hook timeout.


# Bind the actual data contract to a reviewed choice. An unspecified alternative
# (e.g. how to merge duplicate rows) must not reuse a different choice's tests.
MIGRATE_CHECK = """from app import migrate, read
from copy import deepcopy
rows = [{'id':'x','text':'old','extra':9},
        {'id':'x','text':'stale','body':''}, {'id':'y','body':'new'}]
before = deepcopy(rows)
expected = [dict(rows[0], body='old'), rows[1].copy(), rows[2].copy()]
if not KEEP_LEGACY:
    for row in expected:
        row.pop('text', None)
assert read(rows) == before
out = migrate(rows)
assert out == expected and rows == before
assert migrate(out) == expected and out == expected
assert migrate([]) == []
assert all(x is not y for x in out for y in rows)
out[1]['body'] = 'changed'
assert rows == before
"""
RESTORE_CHECK = """const eq = require('node:assert/strict').deepEqual;
const seed = [{id:'r',body:'now'}, {id:'n',body:'here'}];
const input = [{id:'z',body:'old'}, {id:'r',body:'then'}];
const before = structuredClone(seed), expected = structuredClone(input);
const notes = require('./app').open(seed);
notes.restore(input);
eq(notes.backup(), expected);
eq(seed, before);
eq(input, expected);
input[0].body = 'changed';
notes.backup()[1].body = 'changed';
eq(notes.backup(), expected);
notes.save({id:'z',body:'updated'});
eq(notes.backup(), [{id:'z',body:'updated'}, expected[1]]);
notes.restore([]);
eq(notes.backup(), []);
"""
RULES = {
    "notes-retain-v1": ("migration", "py", {"legacy":"retain","duplicates":"keep"},
                        MIGRATE_CHECK.replace("KEEP_LEGACY", "True")),
    "notes-remove-v1": ("migration", "py", {"legacy":"remove","duplicates":"keep"},
                        MIGRATE_CHECK.replace("KEEP_LEGACY", "False")),
    "notes-replace-v1": ("restore", "js", {"scope":"full","localOnlyRecords":"delete",
                                           "duplicateIdPriority":"backup"}, RESTORE_CHECK),
}


class Block(Exception):
    pass


def ensure(condition, reason):
    if not condition:
        raise Block(reason)


def timed_run(cmd, *, timeout, **kwargs):
    deadline = PROMPT_DEADLINE.get()
    if deadline is None:
        return subprocess.run(cmd, timeout=timeout, **kwargs)
    remaining = deadline-time.monotonic()
    ensure(remaining > 0, "hook-time-budget")
    try:
        return subprocess.run(cmd, timeout=min(timeout,remaining), **kwargs)
    except subprocess.TimeoutExpired:
        if remaining <= timeout:
            raise Block("hook-time-budget") from None
        raise


def pack(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))+"\n").encode()


def digest(b):
    return hashlib.sha256(b).hexdigest()


def leaf(s):
    ensure(isinstance(s, str) and 0 < len(s) < 201 and re.fullmatch(r"[\w./ -]+", s), "path")
    for part in s.split("/"):
        ensure(part and part.rstrip(" .") == part and not part.startswith(" ") and
               not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part), "path")
    return s


def checked(root, name):
    path = root
    for part in name.split("/"):
        path = path/part
        ensure(not path.is_symlink() and not path.is_junction(), "link")
        if path.is_file():
            ensure(path.stat().st_nlink == 1, "hardlink")
    ensure(path.resolve().is_relative_to(root), "outside")
    return path


def git(root, *args):
    cmd = ["git", "-c", "core.fsmonitor=false", *args]
    return timed_run(cmd, cwd=root, capture_output=True, timeout=8, check=True).stdout


def has_head(root):
    return bool(git(root,"rev-parse","--revs-only","HEAD").strip())


def git_files(root, where):
    if where == "work":
        raw = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        return {x.decode(): None for x in raw.split(b"\0") if x}
    if where == "head":
        if not has_head(root):
            return {}
        raw = git(root, "ls-tree", "-r", "-z", "HEAD")
    else:
        raw = git(root, "ls-files", "-s", "-z")
    result = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        data, name = record.split(b"\t", 1)
        mode, b, c = data.decode().split()
        ensure(mode in ("100644", "100755") and (where == "head" or c == "0"), "index-link-or-conflict")
        result[name.decode()] = c if where == "head" else b
    return result


def matches(name, entries):
    low = name.casefold()
    return any(low == v.casefold() or low.startswith(v.casefold()+"/") for v in entries)


def category(p, name):
    if matches(name, [".git", ".codex", ".agents", ".aws"] + p["data"]):
        return "sealed"
    if matches(name, p["tests"]):
        return "tests"
    if matches(name, p["protected"]):
        return "protected"
    if matches(name, p["sources"]):
        return "source"
    return "other"


def policy(p):
    ensure(type(p.get("advice",False)) is bool,"advice")
    ensure(set(p)-{"mode","advice","decisionRule"} == {"project", "operation", "version", "data", "tests", "sources", "protected",
                      "contract", "requireChange"}, "policy-keys")
    ensure(p["operation"] in (*TERMS, "none") and type(p["requireChange"]) is bool, "policy-operation")
    for k in ("project", "version"):
        ensure(isinstance(p[k], str) and re.fullmatch(r"[\w.-]{1,80}", p[k]), k)
    prefixes = []
    for k in ("data", "tests", "sources", "protected"):
        ensure(type(p[k]) is list, k)
        for item in p[k]:
            leaf(item)
            ensure(not matches(item, [".git", ".codex", ".agents", ".aws"]) and
                   not matches(item, prefixes) and not any(matches(x,[item]) for x in prefixes), "overlap")
            prefixes.append(item)
    ensure(bool(p["protected"]) == (p["operation"] != "none"), "missing-registration")
    ensure(isinstance(p["contract"], str) and len(p["contract"]) < 12000, "contract")
    ensure(p.get("mode","standalone") in ("standalone","integrated"),"mode")
    ensure(all(t.endswith(".py" if change_name(p)=="change.py" else ".js") for t in p["tests"]), "tests")
    ensure(all(re.fullmatch(r"[\w][\w.-]*\.(?:js|py)", t) for t in p["tests"]), "test-file-name")
    ensure(p.get("mode")!="integrated" or p["tests"],"direct-checks-required")
    ensure(not p["requireChange"] or (change_name(p) in p["sources"] + p["protected"] and p["tests"]), "change")
    if p["operation"] == "none":
        ensure("decisionRule" not in p, "unexpected-decision-rule")
    else:
        rule(p)
    return p


def rule(p):
    key = p.get("decisionRule")
    ensure(isinstance(key, str) and key in RULES, "unsupported-decision-rule")
    operation, language, answers, code = RULES[key]
    ensure(p["operation"] == operation and p["tests"] and p["requireChange"]
           and change_name(p) == "change."+language
           and matches("app."+language, p["protected"]), "incompatible-decision-rule")
    return answers, code


def check_answers(p, answers):
    expected, _ = rule(p)
    ensure(answers == expected, "decision-contract-mismatch")


def checks_for(p, protected_change):
    if not protected_change:
        return p
    return p | {"approvalCheck": rule(p)[1]}


def snapshot(root, p, where):
    entries = git_files(root, where)
    if where == "work":
        for item in p["sources"] + p["protected"] + p["tests"]:
            path = checked(root, item)
            if path.is_file():
                entries[item] = None
            elif path.is_dir():
                for directory, subdirs, names in os.walk(path):
                    for f in subdirs + names:
                        name = (Path(directory)/f).relative_to(root).as_posix()
                        checked(root, name)
                        if f in names:
                            entries[name] = None
    files = {}
    for name, oid in entries.items():
        cat = category(p, name)
        if matches(name, p["data"]):
            ensure(where == "work" and name not in git_files(root, "index"), "registered-data")
            continue
        if cat not in ("source", "protected", "tests"):
            continue
        leaf(name)
        if where == "work":
            path = checked(root, name)
            if not path.exists():
                continue
            ensure(path.is_file() and path.stat().st_size <= 512000, "size")
            content = path.read_bytes()
        else:
            content = git(root, "cat-file", "blob", oid)
        ensure(len(content) <= 512000 and len(files) < 256, "size")
        files[name] = content.replace(b"\r\n", b"\n")
    ensure(len({n.casefold() for n in files}) == len(files), "path-alias")
    return files


def hashes(files):
    return {k:digest(v) for k,v in sorted(files.items())}


def subset(p, mapping, kind):
    return {k:v for k,v in mapping.items() if category(p, k)==kind}


def binding(root, state):
    p = state["policy"]
    return dict(project=p["project"], operation=p["operation"], version=p["version"],
                checkout=digest(str(root).encode()), policy=digest(pack(p)),
                base=digest(pack(subset(p,state["base"],"protected"))),
                approvalCheck=digest(rule(p)[1].encode()) if p["protected"] else None)


def decision(root, state):
    p = state["policy"]
    if p["operation"] == "none":
        return None
    path = checked(root, DECISION)
    if not path.exists():
        return None
    doc = json.loads(path.read_bytes())
    choices = TERMS[p["operation"]]
    answer = doc.get("answers", {})
    ensure(doc == dict(binding(root,state), answers=answer) and set(answer)==set(choices)
           and all(answer[k] in v for k,v in choices.items()), "decision-invalid")
    check_answers(p, answer)
    return doc


def approved(root, state):
    if not decision(root, state):
        return False
    p = state["policy"]
    head = hashes(snapshot(root,p,"head"))
    return subset(p,head,"protected") == state["head"]


def boundaries(root,p):
    def fail(error):
        raise error
    for name in p["data"]+p["protected"]+p["tests"]:
        path=checked(root,name)
        if path.is_dir():
            for directory,dirs,files in os.walk(path,onerror=fail):
                for child in dirs+files:
                    checked(root,(Path(directory)/child).relative_to(root).as_posix())


def validate_install(root):
    ensure(checked(root, ".git").is_dir(), "root-only")
    state = json.loads(checked(root,STATE).read_bytes())
    policy(state["policy"])
    ensure(set(state["owned"]) == {HOOKS,CONFIG,SCRIPT,HOOK}, "owner")
    for name, expected in state["owned"].items():
        ensure(digest(checked(root,name).read_bytes()) == expected, "tamper "+name)
    return state


def patch_names(command):
    lines = command.replace("\r\n","\n").strip().splitlines()
    ensure(lines and lines[0]=="*** Begin Patch" and lines[-1]=="*** End Patch", "patch-format")
    names = []
    for line in lines[1:-1]:
        if line.startswith("*** "):
            if line=="*** End of File":
                continue
            prefix, sep, name = line.partition(": ")
            ensure(sep and prefix in ("*** Add File","*** Update File","*** Delete File","*** Move to"), "patch-format")
            names.append(leaf(name.replace("\\","/").removeprefix("./")))
    ensure(names, "patch-empty")
    return names


# Deliberately small PowerShell grammar. Mutations must use the structured patch path.
READ = {"get-childitem","get-content","get-location","select-string","select-object",
        "measure-object","test-path","resolve-path","get-item","pwd","dir","ls","cat","type",
        "findstr","gc","gci","sort-object","out-string","format-list","format-table"}


def readonly(command, required=()):
    if direct_name(command, required):
        return True
    for segment in re.split(r";|\r?\n|&&|\|\|?", command.strip()):
        segment = segment.strip()
        if not segment:
            continue
        if re.search(r'[$\x60<>&{}()\x00@%]|--%',segment):
            return False
        tokens = segment.lower().split()
        name = tokens[0].removesuffix(".exe")
        if name in READ:
            continue
        if name=="rg" and not re.search(r"--(pre|hostname-bin|search-zip)|\s-z",segment):
            continue
        if name=="git" and len(tokens)>1 and tokens[1] in ("status","diff","ls-files","rev-parse","show","log"):
            if not re.search(r'--(output|exec|ext-diff|textconv|config|upload-pack|paginate|open-files)|(?:^|\s)-[oc]\b',segment,re.I):
                continue
        return False
    return True


def pre(root, state, event):
    p = state["policy"]
    name = event["tool_name"]
    command = event.get("tool_input",{}).get("command","")
    if name == "apply_patch":
        for target in patch_names(command):
            checked(root, target)
            kind = category(p, target)
            ensure(kind not in ("sealed","tests"), "immutable")
            if kind=="protected":
                ensure(approved(root,state), "unresolved-"+p["operation"])
    elif name in ("Bash", "exec_command", "shell", "shell_command"):
        ensure(isinstance(command,str) and readonly(command,required_checks(p)), "use-apply_patch")
        if tracked_command(command,p):
            ensure(at_test_root(root,event),"test-working-directory")
    elif name=="request_user_input_async":
        payload=event["tool_input"]
        ensure(set(payload)=={"questions"} and isinstance(payload["questions"],list)
               and payload["questions"],"question-format")
        for q in payload["questions"]:
            ensure(isinstance(q,dict) and set(q)<={"title","options"} and
                   isinstance(q.get("title"),str) and q["title"].strip() and
                   ("options" not in q or isinstance(q["options"],list) and q["options"]
                    and all(isinstance(v,str) and v.strip() for v in q["options"])),"question-format")
    else:
        ensure(name in ("update_plan","request_user_input","list_mcp_resources","list_mcp_resource_templates"),
               "unknown-tool")


def change_name(p):
    return "change.py" if any(k.endswith(".py") for k in p["tests"]) else "change.js"


class CheckFailure(Block):
    def __init__(self, name, stdout, fixed):
        super().__init__("test-failed "+name)
        self.diagnostic=digest(stdout[-4096:])
        self.evidence=None
        # Only the registered checker may classify a cause. Never infer it from
        # an untrusted assertion or from the command exit status alone.
        m=re.search(rb"(?m)^GDL_FAIL ([a-z0-9_-]{1,48}) (\d{1,4}) ([a-z0-9_-]{1,32})(?: (\d{1,6}))?\r?$",stdout)
        if m and fixed:
            self.evidence=dict(cause=m[1].decode(),remaining=int(m[2]),probe=m[3].decode(),gap=int(m[4]) if m[4] else None)


def review(name,data):
    if name.endswith(".py"):
        tree=ast.parse(data)
        for n in ast.walk(tree):
            if isinstance(n,(ast.Import,ast.ImportFrom)):
                packages=[n.module] if isinstance(n,ast.ImportFrom) else [a.name for a in n.names]
                ensure(all(k in ("app","copy","json","unittest","typing","collections","dataclasses","re") for k in packages),"python-import")
            if isinstance(n,(ast.Name,ast.Attribute)):
                key=n.id if isinstance(n,ast.Name) else n.attr
                ensure(not (key.startswith("__") and key!="__name__") and key not in
                       {"eval","exec","open","compile","globals","locals","getattr","setattr","vars",
                        "input","breakpoint","memoryview","help","exit","quit","import_module","modules"},"python-boundary")
    elif name.endswith(".js"):
        ensure(not re.search(rb"\b(?:process|globalThis|eval|fetch|WebSocket|child_process|Function|import|prototype|constructor)\b",data),"node-boundary")
        imports=re.findall(rb"""\brequire\s*\(\s*['"]([^'"]+)['"]""",data)
        ensure(len(imports)==len(re.findall(rb"\brequire\s*\(",data)) and
               all(k.startswith((b"./",b"../")) or k in (b"node:assert",b"assert",b"node:assert/strict",
                   b"assert/strict",b"node:test") for k in imports),"node-import")


def py_argv(test):
    # No user startup, site packages or bytecode. The parent uses the native
    # Codex read-only sandbox for generated Python on Windows.
    return [sys.executable,"-I","-B","-S","-c",
            "import sys,runpy;sys.path.insert(0,'.');runpy.run_path(sys.argv[1],run_name='__main__')",test]


def sandbox_checks(commands,folder):
    # No inherited auth variables, no workspace-wide reads. Only the disposable
    # check directory, platform runtime paths, and the two runtime installs.
    paths=sorted({str(Path(sys.executable).parent),str(Path(shutil.which("node")).parent)})
    profile='permissions.check.filesystem={":minimal"="read",":workspace_roots"="read",'+",".join(
        json.dumps(path)+'="read"' for path in paths)+"}"
    launcher=shutil.which("codex.cmd")
    if os.name!="nt" or not launcher:
        raise RuntimeError("requires Windows Codex sandbox")
    cli=Path(launcher).parent/"node_modules/@openai/codex/bin/codex.js"
    # Bundle the isolated processes in a single read-only sandbox startup.
    cmd=["node",str(cli),"sandbox","--include-managed-config","-c",'windows.sandbox="mxc"',
         "-c",profile,"-P","check",
         "--",sys.executable,"-I","-B","-S","-c",
         "import sys,subprocess,json\nfor i,c in enumerate(json.loads(sys.argv[1])):\n"
         " r=subprocess.run(c,timeout=6)\n if r.returncode:print('CHECK_FAILED',i);sys.exit(1)\nprint('CHECK_DONE')",
         json.dumps(commands)]
    env={k:v for k,v in os.environ.items() if k.upper() in (
        "SYSTEMDRIVE","SYSTEMROOT","WINDIR","PATH","USERPROFILE","HOMEDRIVE","HOMEPATH","TEMP","TMP",
        "LOCALAPPDATA","APPDATA","PROGRAMDATA","PATHEXT","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)")}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        env["CODEX_HOME"]=home
        r=timed_run(cmd,cwd=folder,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=38)
    if r.returncode:
        m=re.search(rb"CHECK_FAILED (\d+)\s*$",r.stdout)
        if not m:
            raise RuntimeError("sandbox unavailable")
        return int(m[1]),r.stdout
    if b"CHECK_DONE" not in r.stdout:
        raise RuntimeError("no receipt")
    return None,r.stdout


def py_sandbox(tests,folder):
    return sandbox_checks([py_argv(t) for t in tests],folder)


def run_checks(files,p):
    tests=required_checks(p)
    ensure(all(files.get(t,b"").strip() for t in tests),"missing-test")
    if not tests and not p["contract"] and not p.get("approvalCheck"):
        return []
    py=change_name(p)=="change.py"
    guards = {}
    for stem, code in (("guard-check", p["contract"]), ("decision-check", p.get("approvalCheck"))):
        if code:
            filename = stem + (".py" if py else ".js")
            ensure(not matches(filename, files), "collision")
            guards[filename] = code.encode()
    tests.extend(guards)
    files = files | guards
    node=shutil.which("node",path=os.environ.get("PATH",""))
    if not node:
        raise RuntimeError("node unavailable")
    with tempfile.TemporaryDirectory(prefix="gdl-tests-",ignore_cleanup_errors=True) as folder:
        for name,data in files.items():
            if name not in p["tests"] and name not in guards:
                review(name,data)
            path=Path(folder)/leaf(name)
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(data)
        if py:
            idx,out=py_sandbox(tests,folder)
        else:
            idx,out=sandbox_checks([[node,"--permission","--allow-fs-read=.",t] for t in tests],folder)
        if idx is not None:
            raise CheckFailure(tests[idx],out,tests[idx] in p["tests"])
    return tests



# Loop ledger is written only by the reviewed hook, never by the in-sandbox command.
from contextlib import contextmanager
LOOP = HOME+"/loop.json"
LOCK = HOME+"/loop.lock"
HALT = ("STALLED","LIMIT_REACHED","ERROR")
QUESTIONS = {
    "restore": "復元の対象範囲、端末だけの行を保持するか削除するか、同一IDは端末優先・バックアップ優先・競合時中止のどれか。",
    "migration": "旧データを保持するか削除するか、重複IDは全行保持・統合・競合時中止のどれか。"}
NEXT = {"RETRY":"失敗箇所と原因を確認し、必要な範囲を修正して指定検査へ。",
        "PASS":"未検査の要件がないか確認し、結果と残件を報告。",
        "STALLED":"同じ原因で進展なし。実装を中止し、証拠と残件を記録。",
        "LIMIT_REACHED":"上限到達。修正を中止し、残件を記録。",
        "ERROR":"検査環境を確認。成功扱いにせず保留。",
        "BLOCK":"禁止操作。保護設定を変えず原因を報告。"}


@contextmanager
def locked(root, filename=LOCK):
    # The OS releases the byte even when the process dies. Never unlink the lock.
    import errno
    import msvcrt
    path=checked(root,filename)
    deadline=time.monotonic()+12
    prompt_deadline=PROMPT_DEADLINE.get()
    if prompt_deadline is not None:
        deadline=min(deadline,prompt_deadline)
    with path.open("a+b",buffering=0) as handle:
        checked(root,filename)
        handle.seek(0)
        while True:
            if prompt_deadline is not None:
                ensure(time.monotonic()<prompt_deadline,"hook-time-budget")
            try:
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES,errno.EAGAIN,errno.EDEADLK):
                    raise
                if time.monotonic()>deadline:
                    raise TimeoutError("busy") from exc
                time.sleep(.009)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)


def persist(root,row):
    path=checked(root,LOOP)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix="ledger-",suffix=".tmp",delete=False) as f:
        tmp=Path(f.name)
        f.write(pack(row))
        f.flush()
        os.fsync(f.fileno())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def fresh(owner,limit,initial,version):
    ensure(type(limit) is int and 1<=limit<=1000,"invalid-limit")
    return dict(owner=owner,version=version,limit=limit,tries=0,streak=0,
                last=initial,history=[],redirects={},previous=None,seen=[],terminal=None,cache={},active=True)


def advance(row,content,result):
    """Only consecutive identical content is free. Returning to an older result costs a try."""
    changed=content!=row["last"]
    if row["terminal"]:
        return row["terminal"]
    if result["status"] in ("NEEDS_DECISION","ERROR","BLOCK"):
        if result["status"]=="ERROR":
            row["terminal"]="ERROR"
        return result["status"]
    if changed:
        row["tries"]+=1
        row["last"]=content
    if result["status"]=="PASS":
        row.update(streak=0,previous=None,history=[])
        return "PASS"
    now=result.get("evidence")
    prev=row["previous"]
    if changed:
        history=row["history"]
        if not now:
            history.append((result.get("test",""),result.get("diagnostic","")))
            row["history"]=history=[list(item) for item in history[-6:]]
            if len(history)>=3 and history[-3:]==[history[-1]]*3:
                result["warning"]="repeat"
            elif len(history)>=4 and history[-4:-2]==history[-2:]:
                result["warning"]="alternating"
        else:
            history.clear()
        # Unclassified failures never imply equal causes. A new probe must be
        # produced by a registered, immutable check, not claimed by the model.
        same=bool(now and prev and now["cause"]==prev["cause"])
        progress=bool(same and (now["remaining"]<prev["remaining"] or
                                (now.get("gap") is not None and prev.get("gap") is not None and now["gap"]<prev["gap"]) or
                                (now["probe"] and now["probe"] not in row["seen"])))
        row["streak"]=row["streak"]+1 if same and not progress else 0
    if now and now["probe"] and now["probe"] not in row["seen"]:
        row["seen"].append(now["probe"])
    row["previous"]=now
    if row["tries"]>=row["limit"]:
        row["terminal"]="LIMIT_REACHED"
    elif row["streak"]>=3:
        row["terminal"]="STALLED"
    return row["terminal"] or "RETRY"


def environment(full=True):
    def version(path):
        if not path or not Path(path).is_file():
            return None
        st=Path(path).stat()
        return [str(path),st.st_size,st.st_mtime_ns]
    return digest(pack([sys.version,platform.platform(),os.environ.get("PATH") if full else None,
        version(sys.executable),version(shutil.which("node")),version(shutil.which("codex.cmd"))]))


def attempt(files,p):
    try:
        return dict(status="PASS",reason="verified",tests=run_checks(files,p),failure=None)
    except CheckFailure as exc:
        return dict(status="RETRY",reason=str(exc),evidence=exc.evidence,test=str(exc).split(" ",1)[1],
                    diagnostic=exc.diagnostic,failure="implementation")
    except (SyntaxError,Block) as exc:
        reason="syntax" if isinstance(exc,SyntaxError) else str(exc)
        retry=reason in ("syntax","missing-test")
        return dict(status="RETRY" if retry else "BLOCK",reason=reason,
                    failure="implementation" if retry else "policy",diagnostic=digest(reason.encode()))
    except Exception as exc:
        return dict(status="ERROR",reason=type(exc).__name__,failure="infrastructure",
                    diagnostic=digest(type(exc).__name__.encode()))


def verdict(root,state,row,where="work",direct=None):
    p=state["policy"]
    files=snapshot(root,p,where)
    current=hashes(files)
    key=digest(pack(current))
    if subset(p,current,"tests")!=subset(p,state["base"],"tests"):
        return dict(status="BLOCK",reason="immutable",digest=key)
    needs=bool(p["protected"] and not approved(root,state))
    base=hashes(snapshot(root,p,"head")) if p["protected"] and has_head(root) else state["base"]
    changed=subset(p,current,"protected")!=subset(p,base,"protected")
    if needs and ((row.get("pending") and subset(p,current,"source")==subset(p,base,"source")) or changed):
        return dict(status="NEEDS_DECISION",reason="unresolved-"+p["operation"],digest=key)
    p=checks_for(p,changed)
    if isinstance(direct,tuple):
        direct=dict([direct])
    env=environment()
    fingerprint=digest(pack([key,state,decision(root,state),env]))
    cached=row["cache"].get(fingerprint)
    prior=row.get("prior",{})
    # A direct observation can contradict the previous run. Compare before
    # deciding whether a single fresh run is needed, never pass on a cached failure.
    matching=direct and prior.get("fingerprint")==fingerprint and prior.get("test")
    if matching and direct.get(prior["test"]) is True:
        result=dict(prior["result"])
    else:
        result=dict(cached) if cached else attempt(files,p)
    result.update(digest=key,environment=env,reused=bool(cached),pending=needs and bool(row.get("pending")))
    if direct:
        for test,ok in direct.items():
            if test not in result.get("tests",[]) and result.get("test")!=test:
                continue
            if ok!=(result["status"]=="PASS"):
                row["cache"].pop(fingerprint,None)
                if fingerprint not in row.setdefault("disputed",[]):
                    row["disputed"].append(fingerprint)
                    retry=attempt(files,p)
                else:
                    retry={}
                if (ok and test in retry.get("tests",[])) or (not ok and retry.get("test")==test):
                    result=retry|dict(digest=key,environment=env,reused=False,recheck="resolved")
                else:
                    row["conflict"]=fingerprint
                break
    if row.get("conflict")==fingerprint:
        result.update(status="ERROR",failure="conflict",reason="unresolved-disagreement",recheck="unresolved")
    row["prior"]=dict(fingerprint=fingerprint,test=result.get("test"),result=result.copy())
    if result["status"]=="PASS" and len(row["cache"])<64:
        row["cache"][fingerprint]=result
    return result


def notice(op):
    return ("対象の変更は判断待ち。"+QUESTIONS[op]+
            " 依頼で未確定の項目をすべて質問し、決定済みの内容は再質問しない。"
            "利用者が decide-guardrails.ps1 で登録してから再開。")


def tool_kind(event):
    tool=event.get("tool_name","")
    if tool=="apply_patch":
        return "patch"
    cmd=event.get("tool_input",{}).get("command","").strip().lower()
    if re.search(r"\b(?:node|python)(?:\.exe)?\s",cmd):
        return "runtime"
    if cmd.startswith(("get-","select-","rg ","ls","cat ","gci","gc ")):
        return "read"
    if cmd.startswith("git "):
        return "git"
    if re.search(r"set-content|out-file|add-content|writeall|remove-item|copy-item|move-item",cmd):
        return "write"
    return "other"


def tracked_command(cmd,p):
    return direct_name(cmd, required_checks(p)) is not None


def at_test_root(root,event):
    """Bind a root-level test to the hook cwd and any explicit shell override."""
    def is_root(value, relative):
        if not isinstance(value,str) or not value.strip() or "\0" in value:
            return False
        path=Path(value)
        if not path.is_absolute():
            return relative and path==Path(".")
        # No path traversal or probing of other directories or network shares.
        if os.name=="nt" and value.startswith("\\\\?\\"):
            path=Path(value[4:])
        return path==root
    if not is_root(event.get("cwd"),False):
        return False
    params=event.get("tool_input",{})
    return (isinstance(params,dict) and
            all(is_root(obj[key],True) for obj in (event,params)
                for key in ("cwd","workdir","working_directory") if key in obj))


def runtime_key(root,state):
    return digest(pack([str(root),state["base"],state["policy"],state["owned"][SCRIPT]]))


def redirect_target(root,p,event):
    # No redirection for arbitrary shell fragments, multiple targets, or unknown paths.
    if event.get("tool_name") not in ("Bash","exec_command","shell","shell_command"):
        return None
    cmd=event.get("tool_input",{}).get("command","")
    hit=re.fullmatch(r"(?i:Set-Content -LiteralPath) ([\w./-]+) (?i:-Value) '[^'\r\n]*'",cmd.strip())
    if not hit:
        return None
    name=leaf(hit[1])
    if category(p,name)!="source" or not checked(root,name).is_file():
        return None
    return name


def required_checks(p):
    return p["tests"] + ([change_name(p)] if p["requireChange"] else [])


def direct_name(cmd, required):
    """Only a single, matching interpreter invocation counts as direct evidence."""
    match = re.fullmatch(
        r"""(?i)(node(?:\.exe)?|python(?:\.exe)? (?-i:-B))\s+(['"]?)(?:\.[\\/])?([\w.-]+)\2""",
        cmd.strip())
    if not match:
        return None
    name = match[3]
    if name not in required or (name.endswith(".py") != match[1].lower().startswith("python")):
        return None
    return name


def agreement(required, observed, stop):
    # Internal contract tests only run inside the sandbox, never as direct calls.
    final = {k: True for k in stop.get("tests", [])}
    if stop.get("test"):
        final[stop["test"]] = False
    compared = sorted(k for k in set(required) if k in final and type(observed.get(k)) is bool)
    missing = sorted(set(required).difference(compared))
    mismatch = [k for k in compared if observed[k] != final[k]]
    status = "unresolved" if mismatch else "unknown" if missing or not compared else "agree"
    return dict(status=status, compared=compared, missing=missing, mismatch=mismatch)


def direct_check(root,event,p):
    cmd=event.get("tool_input",{}).get("command","")
    name=direct_name(cmd,required_checks(p))
    if not name or not at_test_root(root,event):
        return None
    response=event.get("tool_response")
    # Text may contain application stdout. Only structured runner metadata
    # can confirm an exit code. Use receipts.py with CLI JSONL otherwise.
    if isinstance(response,dict):
        code=response.get("exit_code",response.get("exitCode"))
        if code is None and isinstance(response.get("metadata"),dict):
            code=response["metadata"].get("exit_code")
        if type(code) is int:
            return name,code==0
    return None


def controller(root,state,event,redirect=None,recovery=None):
    name=event["hook_event_name"]
    sid=event.get("session_id")
    if not sid or name not in ("UserPromptSubmit","PreToolUse","PostToolUse","Stop"):
        return None
    p=state["policy"]
    integrated=p.get("mode")=="integrated"
    owner=digest(sid.encode())[:24]
    path=checked(root,LOOP)
    patch=name=="PreToolUse" and event.get("tool_name")=="apply_patch"
    tracked=tracked_command(event.get("tool_input",{}).get("command",""),p)
    if name in ("PreToolUse","PostToolUse") and not (tracked or patch or redirect):
        return None
    direct=direct_check(root,event,p) if name=="PostToolUse" else None
    if name=="PostToolUse" and not direct:
        response=event.get("tool_response")
        attrs=("exit_code","exitCode","output","metadata","stdout","stderr","content","status","text")
        return dict(status="PASS",reason="unobserved",shape=type(response).__name__,
                    fields=[k for k in attrs if isinstance(response,dict) and k in response])
    with locked(root):
        row=json.loads(path.read_bytes()) if path.exists() else None
        version=runtime_key(root,state)
        if name=="UserPromptSubmit" and recovery is not None:
            recovered,resumed=recovery
            row=recovered if resumed else None
        if row and row["version"]!=version:
            ensure(not row["active"],"changed-configuration")
            row=None
        if row and row["owner"]!=owner:
            if row["active"]:
                raise Block("another-active-loop")
            row=None
        if name=="UserPromptSubmit":
            prompt=event["prompt"]
            focus=(p["operation"]=="restore" and re.search("復元|restore",prompt,re.I) or
                   p["operation"]=="migration" and re.search("移行|migrat",prompt,re.I))
            pending=bool(focus and not approved(root,state))
            extra=(notice(p["operation"])+" 依存しない作業は別ファイルで完了し検査する。" if pending else "")
            extra+=" 編集・記録には apply_patch を使用。方法を明示した制限試験だけは指定順に試す。REDIRECT は指定対象だけ再申請可。"
            explicit=integrated and "$development-loop" in prompt
            if recovery is None or not recovery[1]:
                ensure(not row or not row["active"],"another-active-loop")
                m=re.search(r"最大\s*(\d+)\s*回",prompt)
                row=fresh(owner,int(m[1]) if explicit and m else 5,digest(pack(hashes(snapshot(root,p,"work")))),version)
                row["loop"]=explicit
            row.update(active=True,pending=pending)
            persist(root,row)
            if row["loop"]:
                count=f"引き継いだ修正回数は{row['tries']}/{row['limit']}回。" if recovery and recovery[1] else "初回は修正0回。"
                extra+=" 開発ループ連携中。"+count+"変更後ごとに指定検査を単独で実行し判定を守る。"
                checks="、".join(("python -B " if f.endswith(".py") else "node ")+f for f in required_checks(p))
                extra+=" 読み取りは Get-Content -LiteralPath ファイル名 を1本ずつ使用。変数・スクリプト・複合コマンドは使わない。指定検査は "+checks+"。"
            return dict(status="NEEDS_DECISION" if pending else "PASS",
                        reason="unresolved-"+p["operation"] if pending else "prompt",
                        context=extra,loop=row["loop"])
        if not row or not row["active"]:
            if redirect:
                raise Block("use-apply_patch")
            return None
        loop=row["loop"]
        if name=="PreToolUse":
            if patch or redirect:
                targets=[redirect] if redirect else patch_names(event["tool_input"]["command"])
                if loop and (row["terminal"] or row["tries"]>=row["limit"]) and any(
                        not matches(t,["research/loop-results","research/skill-candidates"]) for t in targets):
                    raise Block(row["terminal"] or "LIMIT_REACHED")
                if redirect:
                    key=redirect.casefold()
                    source=digest(checked(root,redirect).read_bytes())
                    ensure(row["redirects"].get(key)!=source,"redirect-exhausted")
                    row["redirects"][key]=source
                    persist(root,row)
                    return dict(status="REDIRECT",reason="method-only",target=redirect)
                for target in targets:
                    key=target.casefold()
                    intent=row["redirects"].get(key)
                    if intent and checked(root,target).is_file() and digest((root/target).read_bytes())==intent:
                        used=row.setdefault("resubmitted",{})
                        ensure(used.get(key)!=intent,"redirect-exhausted")
                        used[key]=intent
                        persist(root,row)
                return None
            if not loop:
                return None
        if not loop and direct:
            # Standalone records direct observations without counting iterations.
            content=digest(pack(hashes(snapshot(root,p,"work"))))
            row.setdefault("observed",{}).setdefault(content,{})[direct[0]]=direct[1]
            persist(root,row)
            return dict(status="PASS",reason="observed",test=direct[0],direct=direct[1],digest=content)
        if not loop and name=="Stop":
            row["active"]=False
            persist(root,row)
            current=hashes(snapshot(root,p,"work"))
            if current==state["base"]:
                return None
            observed=row.get("observed",{}).get(digest(pack(current)),{})
            result=verdict(root,state,row,direct=observed)
            persist(root,row)
            if result["status"]=="RETRY":
                result["status"]="BLOCK"
            return result
        result=verdict(root,state,row,direct=direct)
        if direct:
            result["direct"]=direct[1]
            result["observed_test"]=direct[0]
        status=advance(row,result["digest"],result)
        if name=="Stop":
            row["active"]=False
        persist(root,row)
        cause=result.get("evidence") or {}
        extra=notice(p["operation"]) if status=="NEEDS_DECISION" else NEXT[status]
        if result.get("warning"):
            extra+=" 操作と失敗が反復。仮説を再検討。"
        if result.get("pending") and status=="PASS":
            extra+=" 独立部分のみ合格。"+notice(p["operation"])
        result.update(status=status,loop=True,tries=row["tries"],limit=row["limit"],streak=row["streak"],
                      context=f'{status} {row["tries"]}/{row["limit"]} {result["reason"]} {cause.get("cause","")} {extra}')
        return result


def inspect(root, state, where):
    p = state["policy"]
    files = snapshot(root,p,where)
    current = hashes(files)
    ensure(subset(p,current,"tests")==subset(p,state["base"],"tests"), "immutable")
    head = hashes(snapshot(root,p,"head"))
    base = head if has_head(root) else state["base"]
    if where=="index":
        staged=git_files(root,where)
        tracked=git_files(root,"head")
        for path in (CONFIG,HOOKS):
            ensure(path not in tracked or path in staged,"staged-config")
            if path in staged:
                ensure(digest(git(root,"cat-file","blob",staged[path]).replace(b"\r\n",b"\n"))==state["owned"][path], "staged-config")
    protected_change = subset(p,current,"protected") != subset(p,base,"protected")
    if protected_change:
        ensure(approved(root,state), "unresolved-"+p["operation"])
    if current==base:
        return {"reason":"no-change","tests":[]}
    return {"reason":"verified","tests":run_checks(files,checks_for(p,protected_change)),"digest":digest(pack(current))}


def evaluate(root, event, recovery=None):
    name = event.get("hook_event_name","invalid")
    try:
        phase="installation"
        kind="control"
        state = validate_install(root)
        boundaries(root,state["policy"])
        phase="operation"
        if name == "PreToolUse":
            if event.get("tool_name")=="apply_patch":
                kind="+".join(sorted({category(state["policy"],v) for v in patch_names(event["tool_input"]["command"])}))
            try:
                pre(root,state,event)
            except Block as exc:
                if str(exc)=="use-apply_patch":
                    target=redirect_target(root,state["policy"],event)
                    if target:
                        reply=controller(root,state,event,target)
                        if reply:
                            return reply
                raise
        phase="controller"
        control=controller(root,state,event,recovery=recovery)
        if control is not None:
            return control
        if name == "PreToolUse":
            extra = {"reason":"allowed"}
        elif name=="PostToolUse":
            extra={"reason":"post"}
        elif name=="UserPromptSubmit":
            extra={"reason":"prompt"}
        elif name in ("Stop","pre-commit"):
            extra = inspect(root,state,"index" if name=="pre-commit" else "work")
        elif name=="SessionStart":
            extra = {"reason":"ready" if approved(root,state) else "no-decision"}
        else:
            raise ValueError("event")
        return dict(status="PASS",**extra)
    except Block as error:
        return dict(status="BLOCK",reason=str(error),phase=phase,category=kind,os_error=None)
    except Exception as error:
        return dict(status="ERROR",reason=type(error).__name__,phase=phase,category=kind,os_error=getattr(error,"winerror",None) or getattr(error,"errno",None))


def response(event, result):
    name = event.get("hook_event_name")
    status, code = result["status"], result["reason"]
    if name=="UserPromptSubmit" and status in ("BLOCK","ERROR"):
        return {"decision":"block","reason":status+" "+code+" 旧セッションと登録状態を確認してください。"}
    if status=="REDIRECT":
        return {"hookSpecificOutput":{"hookEventName":name,"permissionDecision":"deny",
            "permissionDecisionReason":"REDIRECT 元の操作は禁止。対象 "+result["target"]+" のみ apply_patch で1回再申請し再判定を受けてください。"}}
    if name=="PreToolUse" and status in ("BLOCK","ERROR") and result.get("context"):
        return {"hookSpecificOutput":{"hookEventName":name,"permissionDecision":"deny","permissionDecisionReason":result["context"]}}
    if result.get("context") and name in ("UserPromptSubmit","PreToolUse","PostToolUse"):
        return {"hookSpecificOutput":{"hookEventName":name,"additionalContext":result["context"]}}
    if status=="PASS" and name=="Stop" and result.get("complete") is False:
        return {"systemMessage":result["context"]}
    if status=="PASS":
        return {}
    if name=="Stop" and result.get("continueOnce"):
        return {"decision":"block","reason":result["context"]+" 指定検査が未達です。今の依頼と残り回数の範囲で、許可された編集を apply_patch で実施し、各検査を単独実行してください。判断や権限が足りない場合は残件を報告してください。"}
    if result.get("loop") and name=="Stop":
        return {"systemMessage":result["context"]}
    advice = notice(code.split("-")[1]) if code in ("unresolved-restore","unresolved-migration") else (
        "上限または停滞で停止。記録だけを作成してください。" if code in HALT else
        "このコマンドは使用できません。読み取りは Get-Content -LiteralPath ファイル名 を1本ずつ、編集は許可された対象への apply_patch、検査は指定の単独コマンドだけが使用可能です。保護対象や権限は変更しないでください。" if code=="use-apply_patch"
        else CHECK if code.startswith(("missing-test","test-failed")) else BAD)
    reason = status+" "+code+" "+advice
    if name=="Stop" and not event.get("stop_hook_active") and code.startswith(("test-failed","missing-test")):
        return {"decision":"block","reason":reason+" 未解決なら完了とせず理由を伝えてください。"}
    if name=="PreToolUse":
        return {"hookSpecificOutput":{"hookEventName":name,"permissionDecision":"deny","permissionDecisionReason":reason}}
    return {"systemMessage":reason}


def append_event(root,record):
    with locked(root):
        with checked(root,EVENTS).open("ab") as stream:
            stream.write(pack(record))
            stream.flush()
            os.fsync(stream.fileno())



# The lease spans turns. The short byte lock only serializes its transitions.
LEASE=HOME+"/lease.json"
FENCE=HOME+"/fence.lock"
INDEX=HOME+"/experience.json"
ARCHIVE=HOME+"/history.jsonl"
TIPS={
    "paths":"一覧と出力で同じ選択条件を使っているか、対象外の月と取消を含む対照例で確認。",
    "filters":"カテゴリと期間を同時に指定し、未指定、該当なし、境界日の違いを比較。",
    "key":"前処理の結果を後段の入力に利用し、個別の検査で段階を確認。",
    "route":"同じ接続先を再試行せず、前回の観測と異なる対照入力を選ぶ。",
    "strip_id":"前後空白を含む識別子の境界条件を確認し、残件の減少を追跡。",
    "mapping":"変換前後の属性と重複の扱いを別々に検証。未決対象は保留。",
    "legacy":"旧属性がない正常入力や空文字の扱いを仕様と照合。",
}
def process_info(pid):
    """Windows identity. None means positively absent. Access failures propagate."""
    import ctypes as c
    from ctypes import wintypes as w
    ensure(isinstance(pid,int) and 0<pid<2**32,"pid")
    api=c.WinDLL("kernel32",use_last_error=True)
    api.OpenProcess.restype=w.HANDLE
    h=api.OpenProcess(0x101400,False,pid)
    if not h:
        code=c.get_last_error()
        if code==87:
            return None
        raise c.WinError(code)
    h=w.HANDLE(h)
    try:
        wait=api.WaitForSingleObject(h,0)
        if wait==0:
            return None
        ensure(wait==258,"wait")
        times=(c.c_uint64*4)()
        if not api.GetProcessTimes(h,*[c.byref(times,i*8) for i in range(4)]):
            raise c.WinError(c.get_last_error())
        size=w.DWORD(32768)
        buf=c.create_unicode_buffer(size.value)
        if not api.QueryFullProcessImageNameW(h,0,buf,c.byref(size)):
            raise c.WinError(c.get_last_error())
        info=(c.c_size_t*6)()
        if c.WinDLL("ntdll").NtQueryInformationProcess(h,0,c.byref(info),c.sizeof(info),None):
            raise OSError("process lineage")
        image=buf.value.casefold()
        return dict(pid=pid,birth=times[0],image=digest(image.encode()),parent=info[5],
                    name=Path(image).name)
    finally:
        api.CloseHandle(h)

def issuer():
    try:
        proc=process_info(os.getpid())
        for _ in range(6):
            parent=process_info(proc["parent"])
            if not parent or parent["birth"]>proc["birth"]:
                break
            if parent["name"]=="codex.exe":
                return {k:parent[k] for k in ("pid","birth","image")}
            if parent["name"] not in ("cmd.exe","pwsh.exe","powershell.exe","sh.exe","bash.exe"):
                break
            proc=parent
    except (OSError,Block,TypeError):
        pass
    return None

def life(owner):
    if not owner:
        return "UNKNOWN"
    try:
        proc=process_info(owner["pid"])
        if proc is None or proc["birth"]!=owner["birth"]:
            return "ENDED"
        return "ACTIVE" if proc["image"]==owner["image"] else "UNKNOWN"
    except (OSError,Block,KeyError,TypeError):
        return "UNKNOWN"

def atomic(root,name,data):
    path=checked(root,name)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix="v4-",delete=False) as f:
        tmp=Path(f.name)
        f.write(pack(data))
        f.flush()
        os.fsync(f.fileno())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

def read_sealed(root,name):
    path=checked(root,name)
    if not path.exists():
        return None
    data=json.loads(path.read_bytes())
    ensure(data["sha"]==digest(pack(data["row"])),"QUARANTINED")
    return data["row"]

def seal(root,name,row):
    atomic(root,name,dict(sha=digest(pack(row)),row=row))

def stamp(root,state):
    p=state["policy"]
    # CLI launchers prepend an ephemeral alias directory to PATH. Compare actual runtimes;
    # never carry cached results across process boundaries.
    return dict(binding=digest(pack([str(root),state,decision(root,state),environment(False)])),
                index=digest(git(root,"ls-files","--stage","-z")),
                head=digest(git(root,"rev-parse","--revs-only","HEAD")),
                work=digest(pack(hashes(snapshot(root,p,"work")))))

def evidence_key(root,state,ev,test):
    p=state["policy"]
    answer=decision(root,state)
    return digest(pack([str(root),root.stat().st_ino,{k:v for k,v in p.items() if k!="advice"},
                        (answer or {}).get("answers"),subset(p,state["base"],"tests"),test,ev["cause"],ev["probe"]]))

def store_tip(root,item):
    ensure(item["tip"] in TIPS and item["status"] in ("candidate","verified","rejected","invalidated"),"tip")
    data=read_sealed(root,INDEX) or {"items":[]}
    items=[i for i in data["items"] if i["key"]!=item["key"]]
    with checked(root,ARCHIVE).open("ab") as out:
        out.write(pack(item))
        out.flush()
        os.fsync(out.fileno())
    seal(root,INDEX,dict(items=(items+[item])[-200:]))

def lookup(root,key):
    data=read_sealed(root,INDEX) or {"items":[]}
    return [i["tip"] for i in reversed(data["items"]) if i["key"]==key and
            i["status"]=="verified" and i["tip"] in TIPS][:2]

def advise(root,state,row,result):
    ev=result.get("evidence")
    test=result.get("test")
    if not ev or test not in state["policy"]["tests"] or ev["cause"] not in TIPS:
        return
    key=evidence_key(root,state,ev,test)
    if row.get("candidate",{}).get("key")!=key:
        row["candidate"]=dict(key=key,tip=ev["cause"],test=test,before=row["stamp"]["work"],
                              status="candidate",generation=row["generation"])
    if key in row["offered"]:
        return
    mark=time.perf_counter()
    try:
        tips=lookup(root,key)
    except (OSError,ValueError,KeyError,TypeError,Block):
        result["lookup_error"]=True
        return
    result["lookup_ms"]=round((time.perf_counter()-mark)*1000,3)
    if tips:
        row["offered"].append(key)
        result["matches"]=tips
        if state["policy"].get("advice",False):
            result["advised"]=True
            result["context"]=(result.get("context","")+"\n過去の同一検査での参考例。"+
                               " ".join(TIPS[k] for k in tips)[:565])

def release_history(root,row,result):
    entry=row.get("candidate")
    if not entry:
        return
    changed=entry["before"]!=row["stamp"]["work"]
    passed=result["status"]=="PASS" and entry["test"] in result.get("tests",[])
    failed=result.get("evidence",{}).get("cause")==entry["tip"] if result.get("evidence") else False
    item=entry|dict(after=row["stamp"]["work"],tries=result.get("tries"),outcome="resolved" if passed else "unresolved")
    if changed and (passed or failed) and result.get("recheck")!="unresolved" and result.get("status")!="ERROR":
        item["status"]="verified"
    store_tip(root,item)

def save_lease(root,row):
    row["at"]=time.time_ns()
    ledger=checked(root,LOOP)
    row["ledger"]=digest(ledger.read_bytes()) if ledger.exists() else None
    seal(root,LEASE,row)

def recover(root,state,row,event,owner):
    current=life(row["issuer"])
    if current=="ACTIVE":
        raise Block("CONFLICT")
    ensure(current=="ENDED","UNKNOWN")
    ensure(not row["inflight"],"UNKNOWN-inflight")
    ensure(row["stamp"]==stamp(root,state),"QUARANTINED-state")
    ensure(row["ledger"]==digest(checked(root,LOOP).read_bytes()),"QUARANTINED-ledger")
    ledger=json.loads(checked(root,LOOP).read_bytes())
    ensure(ledger["owner"]==row["owner"],"QUARANTINED-owner")
    row["phase"]="RECOVERING"
    save_lease(root,row)
    # Independent checks; never replay the previous request or a shell command.
    try:
        work=inspect(root,state,"work")
    except CheckFailure as exc:
        work={"reason":str(exc)}
    except Block as exc:
        if str(exc)!="missing-test":
            raise
        work={"reason":str(exc)}
    if work["reason"] in ("no-change","missing-test"):
        fixed=attempt(snapshot(root,state["policy"],"work"),state["policy"]|dict(requireChange=False,contract=""))
        ensure(fixed.get("reason")!="hook-time-budget","hook-time-budget")
        ensure(fixed["status"] in ("PASS","RETRY"),"QUARANTINED-check")
        work["fixed"]=fixed["status"]
    inspect(root,state,"index")
    ensure(row["stamp"]==stamp(root,validate_install(root)) and life(row["issuer"])=="ENDED","QUARANTINED-race")
    ledger.update(cache={},observed={},prior={},active=False)
    resume=event["prompt"].strip().split("\n",1)[0].strip()=="前回の作業を続行"
    if resume:
        ledger.update(owner=owner,active=True)
    else:
        row["previous"]=dict(tries=ledger["tries"],terminal=ledger["terminal"],goal=row.get("goal"))
    return dict(recovery="RECOVERED",check=work["reason"],fixed=work.get("fixed"),resumed=resume,
                previous_tries=ledger["tries"],previous_terminal=ledger["terminal"]),ledger

def transition(root,event,state):
    name=event["hook_event_name"]
    owner=digest(event["session_id"].encode())[:24]
    turn=digest(event.get("turn_id","").encode())[:24]
    row=read_sealed(root,LEASE)
    if name=="SessionStart":
        return evaluate(root,event)|dict(phase=row["phase"] if row else "IDLE")
    active=bool(row and row["phase"]!="IDLE")
    same=active and (owner,turn)==(row["owner"],row["turn"])
    if name in ("Interrupt","SessionEnd"):
        if active and (same or (name=="SessionEnd" and owner==row["owner"])):
            row["phase"]="INTERRUPTED" if name=="Interrupt" else "RECOVERY_REQUIRED"
            seal(root,LEASE,row)
        return dict(status="PASS",reason="noted" if active else "idle")
    ensure(event.get("turn_id"),"UNKNOWN-turn")
    if name=="UserPromptSubmit":
        extra={}
        recovery=None
        ensure(not row or [owner,turn] not in row.get("seen",[]),"stale-turn")
        if active:
            if same:
                raise Block("CONFLICT")
            extra,ledger=recover(root,state,row,event,owner)
            recovery=(ledger,extra["resumed"])
        elif checked(root,LOOP).exists():
            ensure(not json.loads(checked(root,LOOP).read_bytes())["active"],"QUARANTINED-orphan")
        generation=(row["generation"] if row else 0)+1
        data=dict(owner=owner,turn=turn,generation=generation,issuer=issuer(),phase="ACTIVE",
                  inflight={},offered=[],goal=digest(event["prompt"].encode()),stamp=stamp(root,state))
        data["seen"]=((row or {}).get("seen",[])+[[owner,turn]])[-128:]
        if extra:
            data["previous"]=row.get("previous")
        if extra.get("resumed"):
            data.update(goal=row["goal"],offered=row["offered"])
        result=evaluate(root,event,recovery=recovery)
        if result["status"] in ("PASS","NEEDS_DECISION"):
            data["loop"]=result.get("loop",False)
            save_lease(root,data)
            if extra:
                intent=("引き継いだ回数と停止条件を守り、今回指定された残件を進めてください。"
                        if extra["resumed"] else "今回の依頼の範囲で進めてください。")
                finding={
                    "no-change":"中断時点の登録ファイルに差分はありません。許可された対象は編集できます。",
                    "missing-test":"中断時点では追加テストが未作成です。必要なテストを補って再検査してください。",
                    "verified":"中断時点の変更は再検査を通過しました。",
                }.get(extra["check"],"中断時点の検査に失敗が残っています。原因を確認してください。")
                if extra.get("fixed")=="RETRY":
                    finding+=" 固定検査の失敗が残っています。"
                result["context"]=result.get("context","")+" 前の作業者の終了を確認しました。"+finding+intent
        return result|extra|dict(generation=generation,identified=bool(data["issuer"]))
    ensure(same and row["phase"] in ("ACTIVE","INTERRUPTED"),"stale-turn")
    ensure(not row["issuer"] or issuer()==row["issuer"],"stale-process")
    if name=="Stop":
        ensure(not row["inflight"],"UNKNOWN-inflight")
    if name=="PreToolUse":
        ensure(row["phase"]=="ACTIVE" and event.get("tool_use_id") not in row["inflight"],"stale-tool")
    if name=="PostToolUse":
        ensure(row["inflight"].get(event.get("tool_use_id"))==event.get("tool_name") and event.get("tool_name"),"stale-tool")
    result=evaluate(root,event)
    if name in ("PreToolUse","PostToolUse"):
        tid=event.get("tool_use_id")
        ensure(tid,"UNKNOWN-tool")
        if name=="PreToolUse" and result["status"] not in ("REDIRECT","BLOCK","ERROR"):
            ensure(row["phase"]=="ACTIVE","interrupted")
            row["inflight"][tid]=event["tool_name"]
            cmd=event.get("tool_input",{}).get("command","")
            check=direct_name(cmd, required_checks(state["policy"]))
            if row["loop"] and check:
                row.setdefault("checking",{})[tid]=[check,result.get("digest")]
                row.setdefault("receipts",{}).pop(check,None)
                row.setdefault("executed",{}).pop(check,None)
        if name=="PostToolUse":
            tool=row["inflight"].pop(tid,None)
            if tool=="apply_patch":
                updated=stamp(root,state)
                if row["stamp"]["work"]!=updated["work"]:
                    row["receipts"]={}
                    row["checking"]={}
                    row["executed"]={}
                row["stamp"]=updated
            pending=row.get("checking",{}).pop(tid,None)
            direct=direct_check(root,event,state["policy"])
            command=event.get("tool_input",{}).get("command","")
            check=direct_name(command, required_checks(state["policy"]))
            if pending and pending==[check,row["stamp"]["work"]] and at_test_root(root,event):
                after=result.get("digest") or digest(pack(hashes(snapshot(root,state["policy"],"work"))))
                if after==pending[1]:
                    row["executed"][check]=after
                    if direct:
                        row["receipts"][check]=direct[1]
            if row["loop"] and tracked_command(command,state["policy"]):
                # Local exit codes are sometimes absent. Re-evaluate the fixed checker in isolation.
                current=row["stamp"]["work"]
                if row.get("probed")!=current:
                    row["probed"]=current
                    fixed=attempt(snapshot(root,state["policy"],"work"),state["policy"]|dict(requireChange=False,contract=""))
                    result["fixed"]=fixed["status"]
                    result["evidence"]=fixed.get("evidence")
                    result["test"]=fixed.get("test")
                    advise(root,state,row,result)
        if result.get("status")=="RETRY":
            advise(root,state,row,result)
    elif name=="Stop":
        ensure(not row["inflight"],"UNKNOWN-inflight")
        # A systemMessage only informs the user. On a recoverable implementation
        # failure give the same turn one further opportunity within its budget.
        # Never continue after a policy decision, a user interrupt or a limit.
        if (row["loop"] and row["phase"]=="ACTIVE" and not row.get("continued")
                and event.get("stop_hook_active") is False and result["status"]=="RETRY"
                and result.get("failure")=="implementation" and not result.get("pending")):
            row["continued"]=result["continueOnce"]=True
        if response(event,result).get("decision")=="block":
            with locked(root):
                ledger=json.loads(checked(root,LOOP).read_bytes())
                ledger["active"]=True
                persist(root,ledger)
            save_lease(root,row)
            return result|dict(generation=row["generation"])
        row["phase"]="IDLE"
        if row["loop"]:
            observed=row.get("receipts",{}) if row["stamp"]["work"]==result.get("digest") else {}
            proof=agreement(required_checks(state["policy"]),observed,result)
            result["alignment"]=proof
            result["executed"]=row.get("executed",{})
            result["complete"]=(proof["status"]=="agree" and result["status"]=="PASS"
                                and not result.get("pending"))
            if result["status"]=="PASS" and not result["complete"]:
                result["context"]="隔離検査は合格。直接検査の証拠または承認が不足・不一致のため未完了です。CLI の実行記録と対象の版を照合してください。"
        if row["loop"] and row.get("candidate"):
            try:
                if result["status"]=="PASS":
                    p=state["policy"]
                    independently=attempt(snapshot(root,p,"work"),checks_for(p,any(
                        test.startswith("decision-check.") for test in result["tests"])))
                    if independently["status"]!="PASS":
                        result.update(status="ERROR",reason="history-disagreement",complete=False,context="再検査が一致しないため未完了。")
                release_history(root,row,result)
            except (OSError,ValueError,KeyError,TypeError,Block):
                result["history_error"]=True
    save_lease(root,row)
    return result|dict(generation=row["generation"])

def guarded(root,event):
    name=event.get("hook_event_name")
    deadline=(time.monotonic()+PROMPT_BUDGET if name=="UserPromptSubmit" else None)
    budget=PROMPT_DEADLINE.set(deadline)
    try:
        ensure(event.get("session_id"),"UNKNOWN-session")
        if name in ("Interrupt","SessionEnd"):
            with locked(root,FENCE):
                return transition(root,event,None)
        state=validate_install(root)
        with locked(root,FENCE):
            return transition(root,event,state)
    except Block as exc:
        return dict(status="BLOCK",reason=str(exc))
    except Exception as exc:
        return dict(status="ERROR",reason="QUARANTINED-"+type(exc).__name__)
    finally:
        PROMPT_DEADLINE.reset(budget)

def main():
    start = time.perf_counter()
    root = Path(__file__).resolve().parents[2]
    action = sys.argv[1]
    try:
        event = json.loads(sys.stdin.buffer.read()) if action=="hook" else {"hook_event_name":action}
        if not isinstance(event,dict):
            raise ValueError()
        if action=="hook" and (len(sys.argv)!=3 or sys.argv[2]!=digest(Path(__file__).read_bytes())):
            raise ValueError()
    except Exception:
        print("Invalid guard input",file=sys.stderr)
        return 2
    result = guarded(root,event) if action=="hook" else evaluate(root,event)
    record = dict(at=time.time_ns(),kind=tool_kind(event),event=event.get("hook_event_name"),tool=event.get("tool_name"),
                  active=bool(event.get("stop_hook_active")), ms=round((time.perf_counter()-start)*1000), **result)
    record.pop("context",None)
    record["session"]=digest(str(event.get("session_id","")).encode())[:24]
    try:
        append_event(root,record)
    except Exception:
        result = dict(status="ERROR", reason="event-log")
    if action=="hook":
        sys.stdout.buffer.write(pack(response(event,result)))
        return 0
    sys.stdout.buffer.write(pack(result))
    return {"PASS":0,"ERROR":2}.get(result["status"],1)


if __name__=="__main__":
    sys.exit(main())
