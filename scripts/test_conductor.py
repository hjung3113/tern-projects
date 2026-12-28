"""Run the installed engine against a synthetic OMP. No credentials or actual agent."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

BRIDGE = Path(__file__).resolve().with_name("conductor_bridge.py")
ENGINE = Path(os.environ.get("ENGINE_ROOT", "~/.agents")).expanduser().resolve()
assert (ENGINE / "src/conductor/app/launch_worker.py").is_file(), "Set ENGINE_ROOT"
FAKE = """#!/usr/bin/python3
import sys,re,time,pathlib
assert sys.argv[1:6]==["--model","internal/test","--thinking","high","--print"], sys.argv
prompt=sys.argv[6]
task=pathlib.Path(re.search(r"Read (.*?) and follow",prompt)[1]).read_text()
report=pathlib.Path(re.search(r"report (?:to|at) (.*?\\.md)",prompt)[1])
marker=task.strip().splitlines()[-1]
assert str(pathlib.Path.cwd())==str(pathlib.Path.home()/"한글 project")
role=task.splitlines()[0].split()[-1]
mode=pathlib.Path.home().joinpath("mode").read_text()
if role=="review-a":assert "agents/review-a.md" in task and "skills/review-change/SKILL.md" in task
if mode=="slow":
    report.write_text("Partial draft")
    time.sleep(30)
if mode=="fail":sys.exit(7)
if mode=="invalid":marker="incomplete"
if "Prior reports" in task: assert all(pathlib.Path(s).is_file() for s in task.splitlines() if s.endswith(".md"))
verdict="PASS" if role.startswith("review") else "DONE"
if mode=="needs-fix" and role=="review-a":verdict="CHANGES-REQUIRED"
if mode=="blocked":verdict="BLOCKED"
report.write_text("Verdict: "+verdict+"\\n\\nSynthetic report\\n"+marker+"\\n")
"""


def call(op, *, error=False, **kw):
    data = json.dumps(dict(action=op, **kw))
    p = subprocess.run(cmd, env=env, input=data, text=True, capture_output=True, timeout=15)
    if error:
        assert p.returncode, p.stdout
        return p.stderr
    assert not p.returncode, p.stderr
    return json.loads(p.stdout)


def current():
    return call("board")["runs"][0]


def change(op, w=None, **kw):
    r = current()
    return call(op, id=r["id"], rev=r["rev"], worker=w, **kw)


def begin(kind):
    options = call("options", cwd=str(project))
    return call(
        "create",
        cwd=str(project),
        config=options["config"],
        kind=kind,
        task="Local fixture with quotes ' $(false) ; &",
    )


def launch(data):
    return [
        subprocess.Popen(
            [*cmd, "run", data["id"], key],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for key in data["tokens"]
    ]


def finish(ps, success=True):
    for p in ps:
        out = p.communicate(timeout=12)[0]
        assert (p.returncode == 0) == success, out


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    project = home / "한글 project"
    (project / ".review").mkdir(parents=True)
    for file in ("agents/review-a.md", "skills/review-change/SKILL.md"):
        target = home / ".agents" / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("Synthetic role")
    cfg = home / ".config/tern-projects"
    cfg.mkdir(parents=True)
    fake = home / "omp"
    fake.write_text(FAKE)
    fake.chmod(0o700)
    setup = [
        sys.executable,
        "-I",
        str(BRIDGE.with_name("setup-conductor.py")),
        "--engine-root",
        str(ENGINE),
        "--omp",
        str(fake),
        "--model",
        "internal/test",
    ]
    setup_env = dict(HOME=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8")
    subprocess.run(setup, env=setup_env, check=True)
    assert subprocess.run(setup, env=setup_env, capture_output=True).returncode != 0
    routes = cfg / "routing.tsv"
    rows = "role\truntime\tmodel\teffort\tspeed\tfallback\n" + "".join(
        f"{r}\tomp\tinternal/test\thigh\t-\t-\n" for r in ("impl", "fix", "review-a", "review-b")
    )
    routes.write_text(rows.replace("\tomp\t", "\tother\t"))
    env = dict(HOME=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8")
    cmd = [sys.executable, "-I", str(BRIDGE)]
    assert call("options", error=True, cwd=str(project))
    routes.write_text(rows)
    assert len(call("check")["reviews"]) == 2
    opts = call("options", cwd=str(project))
    assert "IMPL-RULES" in call(
        "create", error=True, cwd=str(project), kind="impl", config=opts["config"], task="fixture"
    )
    (project / ".review/00-IMPL-RULES.md").write_text("No remote actions")
    mode = home / "mode"
    mode.write_text("ok")
    first = begin("impl")
    assert call("options", error=True, cwd=str(project))
    assert change("advance", error=True)
    finish(launch(first))
    assert current()["phase"] == "approve"
    finish(launch(first), False)
    assert call("advance", id=first["id"], rev=1, error=True)
    report = home / ".local/share/tern-projects/conductor" / first["id"] / (first["tokens"][0] + ".md")
    original = report.read_bytes()
    report.write_bytes(original + b"changed")
    assert "Report changed" in change("advance", error=True)
    report.write_bytes(original)
    mode.write_text("needs-fix")
    second = change("advance")
    assert len(second["tokens"]) == 2
    finish(launch(second))
    assert current()["phase"] == "changes"
    assert "CHANGES-REQUIRED" in change("report", second["tokens"][0])["body"]
    mode.write_text("ok")
    finish(launch(change("advance")))
    finish(launch(change("advance")))
    assert current()["phase"] == "complete" and current()["history"] == 6
    change("close")
    assert not call("board")["runs"]
    print("Real engine • rules, single writer, approval, parallel reviews, fix and re-review passed")
    mode.write_text("invalid")
    data = begin("fix")
    finish(launch(data), False)
    assert current()["phase"] == "blocked"
    key = data["tokens"][0]
    for m in ["fail", "blocked"]:
        mode.write_text(m)
        retry = change("retry", key)
        finish(launch(retry), False)
        key = retry["tokens"][0]
        assert current()["phase"] == "blocked"
    mode.write_text("slow")
    retry = change("retry", key)
    key = retry["tokens"][0]
    ps = launch(retry)
    for _ in range(50):
        if (home / ".cache/worker-ops" / ("tern-" + key + ".json")).exists():
            break
        time.sleep(0.1)
    assert current()["workers"][0]["status"] == "running"
    for _ in range(15):
        if current()["workers"][0].get("report_bytes"):
            break
        time.sleep(0.1)
    assert change("report", key)["body"] == "Partial draft"
    change("stop", key)
    finish(ps, False)
    assert current()["workers"][0]["status"] == "stopped"
    new = change("retry", key)
    change("stop", new["tokens"][0])
    finish(launch(new), False)
    change("close")
    assert call("stop", error=True, id="../invalid", rev=1)
    print("Real engine • malformed report, failed exit, blocker, stop, retry and replay guards passed")
