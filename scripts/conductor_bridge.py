"""WSL-only Tern adapter. The locally installed engine owns routes, guides and report rules."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time

# -I excludes the script directory. Load the installed sibling, never the project cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_team as team  # noqa: E402

HOME = Path.home()
CONF = HOME / ".config/tern-projects"
BASE = HOME / ".local/share/tern-projects/conductor"
CACHE = HOME / ".cache/worker-ops"
OPEN = {"queued", "running", "stopping"}
LIMIT = 262144


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def text(path, limit=LIMIT):
    require(path.is_file() and not path.is_symlink(), "Expected a local file")
    with path.open("rb") as f:
        content = f.read(limit + 1)
    require(len(content) <= limit, "File exceeds size limit")
    return content.decode("utf-8")


def save(path, value):
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


@contextlib.contextmanager
def lock():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / ".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def ident(key):
    require(isinstance(key, str) and re.fullmatch("[a-f0-9]{24}", key), "Invalid id")
    return key


def job_path(key):
    return BASE / ident(key) / "run.json"


def load(key):
    return json.loads(text(job_path(key)))


def settings():
    cfg = CONF / "conductor.json"
    c = json.loads(text(cfg, 16384)) if cfg.exists() else {}
    root = Path(c.get("engine_root", HOME / ".agents")).expanduser()
    require(
        root.is_absolute() and (root / "src/conductor/app/launch_worker.py").is_file(),
        "Install Conductor or set engine_root in ~/.config/tern-projects/conductor.json",
    )
    sys.path.insert(0, str(root / "src"))
    route = CONF / "routing.tsv"
    require(route.is_file(), "Configure approved OMP roles in ~/.config/tern-projects/routing.tsv")
    os.environ.update(
        CONDUCTOR_ROUTING=str(route),
        WORKEROPS_QUOTA_CHECK="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
    )
    exe = c.get("omp") or shutil.which("omp") or ""
    require(
        Path(exe).is_absolute() and Path(exe).is_file() and os.access(exe, os.X_OK),
        "Set an absolute WSL omp executable path in conductor.json",
    )
    from conductor.cli.commands.runtimes import read_routing

    rows = read_routing(route)
    roles = {}
    for row in rows:
        role = row["role"]
        require(
            role
            and re.fullmatch(r"(?:impl|fix|review)(?:-[\w-]+)?", role)
            and len(role) <= 60
            and role not in roles,
            "Invalid or duplicate role",
        )
        require(
            row["runtime"] == "omp" and row.get("fallback") in ("-", "", None),
            "Only OMP routes without fallback are allowed",
        )
        for k in ("model", "effort"):
            require(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,159}", row[k] or ""),
                "Set approved model and effort for " + role,
            )
        roles[role] = row["model"], row["effort"]
    require(roles, "No OMP routes")
    return root, str(Path(exe).resolve()), roles


def plan(kind, roles):
    reviews = [r for r in roles if r.startswith("review")]
    require(1 <= len(reviews) <= 4, "Configure one to four review roles")
    if kind == "review":
        return [reviews]
    require(kind in ("impl", "fix") and kind in roles, "Writer role missing")
    return [[kind], reviews]


def latest(run):
    return [run["workers"][k] for k in run["current"]]


def visible(run):
    rows = latest(run)
    if run.get("assistant"):
        rows.append(run["workers"][run["assistant"]])
    return rows


def phase(run):
    if run.get("closed"):
        return "closed"
    rows = latest(run)
    if any(w["status"] in OPEN for w in visible(run)):
        return "active"
    if any(w["status"] != "done" for w in rows):
        return "blocked"
    if any(w["verdict"] == "CHANGES-REQUIRED" for w in rows):
        return "changes"
    return "approve" if run["stage"] + 1 < len(run["steps"]) else "complete"


def recover(run):
    dirty = False
    for w in visible(run):
        state = w["status"]
        if state not in OPEN:
            continue
        if state == "queued":
            if time.time() - w["start"] < 120:
                continue
            reason = "Tern tab did not start"
        else:
            with lease(run, w).open("a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
            reason = "Runner lost. Check the tab before retrying"
        w.update(status="lost", reason=reason, end=time.time())
        dirty = True
    if dirty:
        commit(run)


def lease(run, w):
    return BASE / run["id"] / (w["id"] + ".lock")


def commit(run):
    run["rev"] += 1
    save(job_path(run["id"]), run)


def all_runs():
    for p in sorted(BASE.glob("*/run.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        run = load(p.parent.name)
        recover(run)
        yield run


def validated_reports(run, keys):
    paths = []
    for key in keys:
        file = job_path(run["id"]).parent / (ident(key) + ".md")
        expected = run["workers"][key].get("digest")
        require(
            hashlib.sha256(text(file).encode()).hexdigest() == expected,
            "Report changed since validation. Inspect the workflow before continuing",
        )
        paths.append(file)
    return paths


def enqueue(run, roles, replace=None):
    run.pop("assistant", None)
    ids = []
    for role in roles:
        key = secrets.token_hex(12)
        run["workers"][key] = dict(
            id=key, role=role, status="queued", start=time.time(), stage=run["stage"], verdict="", reason=""
        )
        ids.append(key)
    if replace:
        run["current"][run["current"].index(replace)] = ids[0]
    else:
        run["current"] = ids
    commit(run)
    return dict(id=run["id"], cwd=run["cwd"], tokens=ids)


def ensure_free(cwd):
    for other in all_runs():
        if phase(other) == "closed":
            continue
        if Path(cwd).is_relative_to(other["cwd"]) or Path(other["cwd"]).is_relative_to(cwd):
            raise ValueError("An open workflow already owns this folder. Close it first.")


def routes_for(run):
    root, exe, roles = settings()
    require(
        [str(root.resolve()), exe, {r: list(v) for r, v in roles.items()}] == run["config"],
        "Routing or engine changed. Close and create a new workflow",
    )
    return root, exe, roles


def worker_summary(run, worker):
    row = dict(worker)
    report = job_path(run["id"]).parent / (ident(worker["id"]) + ".md")
    try:
        if report.is_file() and not report.is_symlink():
            stat = report.stat()
            row.update(report_bytes=stat.st_size, report_time=stat.st_mtime)
    except OSError:
        pass
    return row


def snapshot(r):
    return dict(
        id=r["id"],
        rev=r["rev"],
        cwd=r["cwd"],
        task=r["task"][:120],
        kind=r["kind"],
        phase=phase(r),
        step=r["stage"] + 1,
        count=len(r["steps"]),
        next_step="fix"
        if phase(r) == "changes"
        else " + ".join(r["steps"][r["stage"] + 1])
        if phase(r) == "approve"
        else "",
        workers=[worker_summary(r, w) for w in visible(r)],
        team=r.get("team", ""),
        alias=r.get("alias", ""),
        can_fix="fix" in r["config"][2] and (Path(r["cwd"]) / ".review/00-IMPL-RULES.md").is_file(),
        history=len(r["workers"]),
    )


def options(q):
    repos = team.selected(q["scope"], q["version"], q["aliases"])
    choices = [request(dict(action="options", cwd=r["cwd"])) for r in repos]
    items = [
        item for item in choices[0]["items"] if item["label"] == "review" or all(r["rules"] for r in repos)
    ]
    return dict(repos=repos, items=items, config=choices[0]["config"])


def create_team(q):
    data = options(q)
    require(
        data["config"] == q["config"] and any(x["label"] == q["kind"] for x in data["items"]),
        "Team configuration changed",
    )
    require(
        len(data["repos"]) * len(plan(q["kind"], data["config"][2])[0]) <= 16,
        "Select fewer repositories (16 tabs per dispatch)",
    )
    info = team.catalog(q["scope"])
    room = dict(
        id=secrets.token_hex(12),
        scope=q["scope"],
        name=info["name"],
        members={},
        messages=[],
        rev=0,
        closed=False,
    )
    jobs = []
    try:
        for repo in data["repos"]:
            job = request(
                dict(action="create", kind=q["kind"], task=q["task"], cwd=repo["cwd"], config=q["config"])
            )
            jobs.append(job)
            r = load(job["id"])
            r.update(team=room["id"], alias=repo["alias"])
            room["members"][repo["alias"]] = dict(run=r["id"], cwd=r["cwd"])
            commit(r)
        team.valid(room)
        team.save(room)
    except Exception:
        # No token is returned to the window until every reservation succeeds.
        for job in jobs:
            r = load(job["id"])
            r["closed"] = True
            commit(r)
        raise
    return dict(batch=jobs, team=room["id"])


def board(q):
    project = team.catalog(q["scope"]) if q.get("scope") else None
    paths = {repo["cwd"] for repo in project["repos"]} if project else set()
    rooms = {}
    runs = []
    for r in all_runs():
        if r.get("closed"):
            continue
        row = snapshot(r)
        if r.get("team"):
            key = r["team"]
            if key not in rooms:
                try:
                    room = team.read(key)
                except (OSError, ValueError, KeyError, TypeError):
                    if not project or r["cwd"] in paths:
                        row.update(
                            hold=True, issue="묶음 기록을 읽을 수 없습니다. 워커 중단 후 기록을 확인하세요."
                        )
                        runs.append(row)
                    continue
                if project and room["scope"] != project["scope"]:
                    continue
                rooms[key] = team.summary(room)
            summary = rooms[key]
            if summary["issue"] or summary["pending"]:
                row["hold"] = True
                if row["phase"] == "complete":
                    row["phase"] = "waiting"
        elif project and r["cwd"] not in paths:
            continue
        runs.append(row)
    return dict(runs=runs, teams=list(rooms.values()), **({"project": project} if project else {}))


def team_action(q):
    room = team.read(q["team"])
    require(room["rev"] == q["revision"], "Team changed. Refresh first")
    if q["op"] == "archive":
        runs = [load(v["run"]) for v in room["members"].values()]
        for r in runs:
            recover(r)
            require(phase(r) != "active", "Stop or finish all workers first")
        for r in runs:
            r["closed"] = True
            commit(r)
        room["closed"] = True
        team.save(room)
        return {}
    team.valid(room)
    endpoint = room["members"][q["sender"]]
    r = load(endpoint["run"])
    team.member(room, r)
    _, _, roles = routes_for(r)
    if q["op"] == "assist":
        recover(r)
        require(phase(r) != "active" and not r.get("closed"), "A worker is already active")
        require(len(r["workers"]) < 50, "Attempt limit reached")
        message = team.entry(room, q["parent"])
        require(message["recipient"] == r["alias"], "Wrong recipient")
        thread = team.entry(room, message["parent"]) if message["parent"] else message
        require(not thread["resolved"], "Thread already closed")
        require(
            message["parent"] or not any(m["parent"] == message["id"] for m in room["messages"]),
            "Already answered",
        )
        key = secrets.token_hex(12)
        role = plan("review", roles)[0][0]
        r["workers"][key] = dict(
            id=key,
            role=role,
            status="queued",
            start=time.time(),
            stage=r["stage"],
            verdict="",
            reason="",
            discussion=message["id"],
        )
        r["assistant"] = key
        commit(r)
        return dict(id=r["id"], tokens=[key], cwd=r["cwd"])
    return team.exchange(room, r["alias"], "operator", q)


def mailbox():
    parser = argparse.ArgumentParser(prog="team mail")
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("inbox")
    ask = commands.add_parser("ask")
    ask.add_argument("to")
    ask.add_argument("subject", choices=["question", "dependency", "missing"])
    for cmd in ("reply", "ack", "resolve"):
        commands.add_parser(cmd).add_argument("parent")
    q = vars(parser.parse_args(sys.argv[2:]))
    if q["op"] in ("ask", "reply"):
        q["body"] = sys.stdin.read(1201)
    with lock():
        r = load(os.environ.get("TERN_TEAM_RUN", ""))
        recover(r)
        key = ident(os.environ.get("TERN_TEAM_WORKER", ""))
        require(
            not r.get("closed")
            and key in [w["id"] for w in visible(r)]
            and r["workers"][key]["status"] == "running",
            "Worker is not active",
        )
        require(Path.cwd().is_relative_to(Path(r["cwd"])), "Wrong repository")
        routes_for(r)
        room = team.read(r["team"])
        team.member(room, r)
        print(json.dumps(team.exchange(room, r["alias"], key, q), ensure_ascii=False))
    return 0


def request(q):
    op = q["action"]
    if op == "check":
        root, _, roles = settings()
        from conductor.cli.worker_wiring import worker_services
        from conductor.app.launch_worker import launch_worker

        worker_services(root / "skills/orca-dispatch-recipes/scripts")
        return {"engine": launch_worker.__name__, "roles": list(roles), "reviews": plan("review", roles)[0]}
    if op == "board":
        return board(q)
    if op == "team-options":
        return options(q)
    if op == "team-create":
        return create_team(q)
    if op == "team-action":
        return team_action(q)
    if op in ("options", "create"):
        raw = q["cwd"]
        require(
            raw.startswith("/") and not raw.startswith("//") and not any(ord(c) < 32 for c in raw),
            "Select a WSL project folder",
        )
        cwd = str(Path(raw).resolve(strict=True))
        require(Path(cwd).is_dir(), "Invalid project directory")
        ensure_free(cwd)
        root, exe, roles = settings()
        kinds = ["review"] + [r for r in ("impl", "fix") if r in roles]
        config = [str(root.resolve()), exe, {r: list(v) for r, v in roles.items()}]
        if op == "options":
            return {
                "items": [
                    dict(label=k, detail=" → ".join(" + ".join(x) for x in plan(k, roles))) for k in kinds
                ],
                "cwd": cwd,
                "config": config,
            }
        require(config == q["config"] and raw == cwd, "Configuration changed, select again")
        task = q["task"].strip()
        require(0 < len(task) <= 4000 and "\0" not in task, "Enter a task of 1–4000 characters")
        steps = plan(q["kind"], roles)
        if steps[0][0] in ("impl", "fix"):
            require(
                (Path(cwd) / ".review/00-IMPL-RULES.md").is_file(), "Prepare .review/00-IMPL-RULES.md first"
            )
        key = secrets.token_hex(12)
        job_path(key).parent.mkdir(mode=0o700)
        run = dict(
            id=key,
            rev=0,
            cwd=cwd,
            kind=q["kind"],
            config=config,
            task=task,
            steps=steps,
            workers={},
            stage=0,
            current=[],
            previous=[],
        )
        return enqueue(run, steps[0])
    r = load(q["id"])
    recover(r)
    require(not r.get("closed") and r["rev"] == q["rev"], "Workflow changed. Refresh first")
    state = phase(r)
    if r.get("team"):
        require(op != "close", "Archive the team together")
        if op in ("advance", "retry"):
            room = team.read(r["team"])
            team.valid(room)
            team.member(room, r)
            if op == "advance":
                require(not team.open_requests(room), "Resolve cross-repository requests first")
    if op == "close":
        require(state != "active", "Stop outstanding work first")
        r["closed"] = True
        commit(r)
        return {}
    if op == "advance":
        require(state in ("changes", "approve"), "Approval unavailable")
        _, _, roles = routes_for(r)
        if state == "changes":
            require("fix" in roles and len(r["steps"]) < 8, "No fix route or round limit reached")
            require(
                (Path(r["cwd"]) / ".review/00-IMPL-RULES.md").is_file(),
                "Prepare .review/00-IMPL-RULES.md first",
            )
            r["steps"].extend(plan("fix", roles))
        validated_reports(r, r["current"])
        r["previous"] = list(r["current"])
        r["stage"] += 1
        return enqueue(r, r["steps"][r["stage"]])
    key = ident(q["worker"])
    require(key in [w["id"] for w in visible(r)], "Worker was replaced")
    w = r["workers"][key]
    if op == "report":
        if w.get("digest"):
            validated_reports(r, [key])
        body = text(job_path(r["id"]).parent / (key + ".md"))
        return {"body": body[:6000], "more": len(body) > 6000}
    if op == "stop":
        require(w["status"] in ("running", "queued"), "Worker already ended")
        if w["status"] == "queued":
            w.update(status="stopped", end=time.time())
        else:
            w["status"] = "stopping"
        commit(r)
        return {}
    require(
        op == "retry" and key in r["current"] and state == "blocked" and w["status"] not in OPEN | {"done"},
        "Retry available after all workers stop",
    )
    require(len(r["workers"]) < 50, "Attempt limit reached")
    routes_for(r)
    return enqueue(r, [w["role"]], key)


class TernTerminal:
    """Conductor terminal port for an already-open local Tern tab."""

    def __init__(self, exe, identify, env):
        self.env = env
        self.identify = identify
        self.exe = exe
        self.child = None

    def listed(self):
        # Never consult another terminal service or assume an unrelated writer exited.
        return None

    def start(self, spec, command, state, runtime):
        require(
            command.argv == ["omp", "--model", spec.model, "--thinking", spec.effort],
            "Unexpected OMP adapter contract",
        )
        self.child = subprocess.Popen(
            [self.exe, *command.argv[1:], "--print", spec.prompt],
            cwd=spec.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"pid": self.child.pid, "pid_identity": self.identify(self.child.pid), "tern_managed": True}

    def stop(self):
        child = self.child
        if child and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            except ProcessLookupError:
                child.wait()


def brief(run, w, marker):
    review = w["role"].startswith("review")
    if not review:
        require((Path(run["cwd"]) / ".review/00-IMPL-RULES.md").is_file(), "Missing implementation rules")
    guide = "review-change" if review else "implement-change"
    root = Path(run["config"][0])
    context = [f"Role: {w['role']}", run["task"]]
    for relative in [Path("skills") / guide / "SKILL.md", Path("agents") / (w["role"] + ".md")]:
        for base in (root, HOME / ".agents"):
            file = base / relative
            if file.is_file():
                context.append(f"Consult {file} for local role guidance within the assigned scope.")
                break
    focus = {
        "review-quality": "Check correctness, edge cases and test coverage. Cite affected code.",
        "review-consistency": "Check interfaces, conventions and cross-module behavior. Cite affected code.",
    }.get(w["role"])
    if focus:
        context.append(focus)
    if run.get("team"):
        room = team.read(run["team"])
        team.valid(room)
        team.member(room, run)
        context.append(team.instructions(room, run["alias"]))
        if w.get("discussion"):
            context = [
                context[0],
                context[-1],
                "Read-only follow-up for message "
                + w["discussion"]
                + ". Inspect the inbox. Reply or verify the answer and resolve if supported. Do not perform the original task again. Report what remains open.",
            ]
    if run["previous"] and not w.get("discussion"):
        context.append("Prior reports for this stage:")
        context.extend(str(path) for path in validated_reports(run, run["previous"]))
    context.append(
        "Only perform the assigned local work. No external lookups, push, publishing or delegation."
    )
    if review:
        context.append(
            "Read only except for your report and the assigned team mailbox. Start the report with one Verdict line. "
            "Choose PASS, PASS-WITH-NITS or CHANGES-REQUIRED."
        )
    else:
        context.append(
            "Follow .review/00-IMPL-RULES.md. Start the report with Verdict: DONE or Verdict: BLOCKED."
        )
    context.extend(["End the finished report with this exact line:", marker])
    return "\n\n".join(context) + "\n"


def run_worker(rid, key):
    folder = job_path(rid).parent
    ident(key)
    with lock():
        r = load(rid)
        require(key in [w["id"] for w in visible(r)] and not r.get("closed"), "Invalid worker")
        w = r["workers"][key]
        require(w["status"] == "queued" and time.time() - w["start"] < 120, "Expired or consumed request")
        held = lease(r, w).open("a")
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        w.update(status="running", start=time.time())
        commit(r)
    outcome, reason, verdict = "failed", "Worker interrupted", ""
    terminal = record = digest = None
    cancelled = False

    def stop_requested(*_):
        nonlocal cancelled
        cancelled = True

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop_requested)
    try:
        root, exe, roles = routes_for(r)
        from conductor.cli.worker_wiring import worker_services, select_launch
        from conductor.app.launch_worker import LaunchOptions, launch_worker
        from conductor.app.worker_files import read_state, state_lock, write_durable
        from conductor.domain.report import parse_worker_verdict, parse_review_verdict
        from conductor.domain.worker import ReportEvidence

        scripts = root / "skills/orca-dispatch-recipes/scripts"
        services = worker_services(scripts)
        env = {k: v for k, v in os.environ.items() if not k.startswith("TERN_TEAM_")}
        if r.get("team"):
            env.update(TERN_TEAM_CLI=str(Path(__file__).resolve()), TERN_TEAM_RUN=rid, TERN_TEAM_WORKER=key)
        terminal = TernTerminal(exe, services.process.identify, env)
        services = dataclasses.replace(services, terminal=terminal)
        task, report = folder / (key + ".task"), folder / (key + ".md")
        marker = "TERN_DONE_" + key
        task.write_text(brief(r, w, marker))
        name = "tern-" + key
        options = LaunchOptions(name, w["role"], r["cwd"], str(task), str(report), marker, str(CACHE))
        choose = select_launch(scripts, services.process, w["role"])

        def approved(opts):
            plan = choose(opts)
            require(
                plan.runtime_name == "omp"
                and plan.role == w["role"]
                and (plan.model, plan.effort) == roles[w["role"]]
                and plan.start_override is None,
                "Unapproved engine route",
            )
            return plan

        print(f"Conductor  ·  {w['role']}  ·  {r['cwd']}\nReport  {report}", flush=True)
        record = launch_worker(options, services, approved, lambda msg: print(msg, file=sys.stderr))
        while terminal.child.poll() is None:
            with lock():
                status = load(rid)["workers"][key]["status"]
            if cancelled or status == "stopping":
                cancelled = True
                terminal.stop()
                break
            time.sleep(0.5)
        if cancelled:
            outcome, reason = "stopped", "Stopped by operator or tab closure"
        elif terminal.child.returncode:
            reason = "OMP exit " + str(terminal.child.returncode)
        else:
            body = text(report)
            review = w["role"].startswith("review")
            digest = hashlib.sha256(body.encode()).hexdigest()
            evidence = ReportEvidence.from_text(
                report.stat().st_mtime, record["started_at"], body, marker, review=review
            )
            verdict = ((parse_review_verdict if review else parse_worker_verdict)(body) or "").upper()
            require(evidence.mtime and verdict, "Check report freshness, verdict and completion marker")
            outcome, reason = (
                ("blocked", "Worker reported a blocker") if verdict == "BLOCKED" else ("done", "")
            )
    except Exception as exc:
        reason = str(exc)[:200] or type(exc).__name__
    finally:
        try:
            if terminal:
                terminal.stop()
            if record:
                path = CACHE / (record["name"] + ".json")
                with state_lock(path):
                    current = read_state(path)
                    require(current.get("sentinel") == marker, "Engine record changed")
                    current.update(
                        result="done" if outcome == "done" else "failed",
                        finished_at=time.time(),
                        tern_result=outcome,
                        tern_verdict=verdict,
                    )
                    write_durable(path, current)
        except Exception as exc:
            outcome, reason = "failed", "Finalization failed: " + str(exc)[:150]
        with lock():
            r = load(rid)
            r["workers"][key].update(
                status=outcome, reason=reason, verdict=verdict, digest=digest, end=time.time()
            )
            commit(r)
        held.close()
    print(outcome, verdict, reason, flush=True)
    return 0 if outcome == "done" else 1


def main():
    os.umask(0o077)
    if sys.argv[1:2] == ["mail"]:
        return mailbox()
    if len(sys.argv) == 4 and sys.argv[1] == "run":
        return run_worker(*sys.argv[2:])
    require(len(sys.argv) == 1, "Invalid invocation")
    msg = json.loads(sys.stdin.buffer.read(32769))
    with lock():
        print(json.dumps(request(msg), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print(str(err)[:300], file=sys.stderr)
        sys.exit(1)
