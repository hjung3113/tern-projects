"""End-to-end local repo coordination with the release indexer, real Conductor and synthetic OMP."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
binary = here.parent / "indexer/target/release/tern-projects"
engine = Path(os.environ.get("ENGINE_ROOT", "~/.agents")).expanduser().resolve()
cmd = [sys.executable, "-I", here / "conductor_bridge.py"]
fake = r"""#!/usr/bin/python3
import json,os,pathlib,re,subprocess,sys
prompt=sys.argv[6]
task=pathlib.Path(re.search(r"Read (.*?) and follow",prompt)[1]).read_text()
report=pathlib.Path(re.search(r"report (?:to|at) (.*?\.md)",prompt)[1])
assert "TERN_TEAM_CLI" in task and "R3=" not in task
def mail(*args,body="",fail=False):
    p=subprocess.run([sys.executable,"-I",os.environ["TERN_TEAM_CLI"],"mail",*args],text=True,
                     env=os.environ,input=body,capture_output=True,timeout=12)
    assert bool(p.returncode)==fail,p.stderr
    if not fail:return json.loads(p.stdout)
box=mail("inbox")
if "Read-only follow-up" in task:
    m=box["messages"][-1]
    if box["repo"]=="R2":
        mail("ack",m["id"])
        mail("reply",m["id"],body="schema v2")
    else:
        assert m["body"]=="schema v2"
        mail("resolve",m["parent"])
elif box["repo"]=="R1" and "Role: impl" in task:
    mail("ask","R3","missing",body="outside team",fail=True)
    mid=mail("ask","R2","missing",body="missing schema?")["queued"]
    mail("resolve",mid,fail=True)
result="PASS" if task.startswith("Role: review") else "DONE"
report.write_text("Verdict: "+result+"\n"+task.strip().splitlines()[-1]+"\n")
"""


def request(action, error=False, **kwargs):
    p = subprocess.run(
        cmd,
        env=env,
        input=json.dumps(dict(action=action, **kwargs)),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert (p.returncode != 0) == error, (action, p.stderr, p.stdout)
    return p.stderr if error else json.loads(p.stdout)


def launch(job):
    ps = [
        subprocess.Popen(
            cmd + ["run", job["id"], key],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for key in job["tokens"]
    ]
    for p in ps:
        out = p.communicate(timeout=25)[0]
        assert not p.returncode, out


def board():
    return request("board", scope=scope)


def edit(op, who="", **kwargs):
    r = board()["teams"][0]
    return request("team-action", op=op, team=r["id"], revision=r["rev"], sender=who, **kwargs)


with tempfile.TemporaryDirectory() as temp:
    home = Path(temp)
    env = dict(HOME=temp, PATH="/usr/bin:/bin", LANG="C.UTF-8")
    omp = home / "omp"
    omp.write_text(fake)
    omp.chmod(0o700)
    subprocess.run(
        [
            sys.executable,
            "-I",
            here / "setup-conductor.py",
            "--engine-root",
            engine,
            "--omp",
            omp,
            "--model",
            "internal/test",
        ],
        env=env,
        check=True,
    )
    repos = [home / name for name in ["UI 화면", "API", "private"]]
    for repo in repos:
        subprocess.run(["git", "init", "-q", repo], env=env, check=True)
        (repo / ".review").mkdir()
        (repo / ".review/00-IMPL-RULES.md").write_text("Synthetic fixture")
        (repo / "README").write_text("fixture")
        subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
        subprocess.run(
            [
                "git",
                "-C",
                repo,
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ],
            check=True,
            env=env,
        )
    db = home / ".local/share/tern-projects/index.sqlite"

    def save(folders, id=None):
        payload = dict(op="project-save", name="team", icon="folder", folders=list(map(str, folders)), id=id)
        out = subprocess.run(
            [binary, "--db", db, "library"],
            env=env,
            text=True,
            input=json.dumps(payload),
            capture_output=True,
        )
        assert not out.returncode, out.stderr
        r = json.loads(out.stdout)["project"]
        return str(r["id"]) + "-" + str(r["created_ms"])

    scope = save(repos)
    other = save(repos[1:])
    before = board()["project"]["version"]
    manifest = repos[0] / ".tern/requires.json"
    manifest.parent.mkdir()
    manifest.write_text('["../invalid"]')
    assert board()["project"]["repos"][0]["warning"]
    manifest.write_text('["API","absent"]')
    request("team-options", scope=scope, aliases=["R1", "R2"], version=before, error=True)
    data = board()["project"]
    needs = data["repos"][0]["needs"]
    assert needs[0]["alias"] == "R2" and needs[1]["issue"] == "누락"
    assert len(data["repos"]) == 3
    selected = dict(scope=scope, aliases=["R1", "R2"], version=data["version"])
    request("team-options", scope=scope, aliases=["R1", "R1"], version=data["version"], error=True)
    request("team-options", scope=other, aliases=["R1", "R2"], version=data["version"], error=True)
    rules = repos[1] / ".review/00-IMPL-RULES.md"
    rules.unlink()
    no_rules = request(
        "team-options", scope=scope, aliases=["R1", "R2"], version=board()["project"]["version"]
    )
    assert [r["label"] for r in no_rules["items"]] == ["review"]
    rules.write_text("Synthetic fixture")
    opts = request("team-options", **selected)
    group = request("team-create", **selected, kind="impl", task="Coordinate schema", config=opts["config"])
    request("team-create", **selected, kind="impl", task="Double", config=opts["config"], error=True)
    assert not request("board", scope=other)["teams"]
    request("options", cwd=str(repos[0] / ".review"), error=True)
    one, two = group["batch"]
    launch(two)
    launch(one)
    first = next(r for r in board()["runs"] if r["alias"] == "R1")
    assert "Resolve" in request("advance", error=True, id=first["id"], rev=first["rev"])
    room = board()["teams"][0]
    assert room["pending"] == 1 and len(room["messages"]) == 1
    msg = room["messages"][0]
    edit("reply", "R1", parent=msg["id"], body="self", error=True)
    launch(edit("assist", "R2", parent=msg["id"]))
    room = board()["teams"][0]
    assert room["pending"] == 1 and room["messages"][0]["ack"]
    edit("assist", "R2", parent=msg["id"], error=True)
    edit("resolve", "R2", parent=msg["id"], error=True)
    launch(edit("assist", "R1", parent=room["messages"][1]["id"]))
    assert board()["teams"][0]["pending"] == 0
    edit("assist", "R1", parent=room["messages"][1]["id"], error=True)
    request("team-action", op="archive", team=room["id"], revision=room["rev"], error=True)
    late = edit("ask", "R1", to="R2", body="confirm?", subject="dependency")
    edit("reply", "R2", parent=late["queued"], body="yes")
    edit("resolve", "R1", parent=late["queued"])
    for run in board()["runs"]:
        launch(request("advance", id=run["id"], rev=run["rev"]))
    assert all(r["phase"] == "complete" for r in board()["runs"])
    save([repos[1], repos[0], repos[2]], scope.split("-")[0])
    assert board()["teams"][0]["issue"]
    save([repos[0], repos[2]], scope.split("-")[0])
    assert board()["teams"][0]["issue"]
    edit("ask", "R1", to="R2", body="removed", error=True)
    edit("archive")
    assert not board()["teams"] and not board()["runs"]
    print(
        "Team: project identity, selection, 2-way worker mailbox, late reply, ACK vs resolve, review gate, removal and archive passed"
    )
