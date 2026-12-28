"""Run with unshare -Urn. Apply an inherited fail-stop rule for new IP sockets."""

import ctypes as c
import json
import os
from pathlib import Path
import resource
import signal
import socket
import subprocess
import sys
import tempfile


class Comparison(c.Structure):
    _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("a", c.c_uint64), ("b", c.c_uint64)]


def block_inet():
    sec = c.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = c.c_void_p
    sec.seccomp_init.argtypes = [c.c_uint32]
    sec.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Comparison)]
    sec.seccomp_load.argtypes = [c.c_void_p]
    sec.seccomp_release.argtypes = [c.c_void_p]
    ctx = sec.seccomp_init(0x7FFF0000)  # ALLOW by default in this test process
    assert ctx
    nr = sec.seccomp_syscall_resolve_name(b"socket")
    assert nr >= 0
    for family in [socket.AF_INET, socket.AF_INET6]:
        rule = Comparison(0, 4, family, 0)  # SCMP_CMP_EQ
        assert sec.seccomp_rule_add_array(ctx, 0x80000000, nr, 1, c.byref(rule)) == 0
    assert sec.seccomp_load(ctx) == 0
    sec.seccomp_release(ctx)


if not __debug__:
    raise SystemExit("Run with assertions enabled")
assert [line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]] == [
    "lo"
], "Run under unshare -Urn"
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
root = Path(__file__).resolve().parents[1]
binary = root / "indexer/target/release/tern-projects"
assert binary.is_file()
block_inet()
for family in (socket.AF_INET, socket.AF_INET6):
    probe = subprocess.run([sys.executable, "-I", "-c", f"import socket; socket.socket({int(family)})"])
    assert probe.returncode == -signal.SIGSYS, probe.returncode
print("Control: both IPv4/IPv6 socket creation attempts stopped by SIGSYS", flush=True)
with tempfile.TemporaryDirectory() as d:
    home = Path(d)
    project = home / "local project"
    (project / ".tern").mkdir(parents=True)
    (project / ".tern/workspace.json").write_text('{"tabs":[{},{"command":"omp"}]}')
    env = dict(HOME=d, TERN_PROJECTS_HOME=d, PATH="/usr/bin:/bin", LANG="C.UTF-8")

    def run(*args, payload=None, reject=False):
        p = subprocess.run(
            [binary, "--db", home / "data/index.sqlite", *args],
            input=json.dumps(payload) if payload else None,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert p.returncode == int(reject), (args, p.returncode, p.stderr)
        if not reject:
            return json.loads(p.stdout)

    run("index")
    run("projects")
    run("query", "--q", "fixture")
    for payload in [
        {"op": "local-tools", "action": a, "cwd": str(project)}
        for a in ("check", "workers", "skills", "layout")
    ] + [
        {"op": "project-save", "name": "Local", "icon": "folder", "folders": [str(project)]},
        {"op": "launch-plan", "harness": "terminal", "cwd": str(project)},
        {"op": "harnesses", "refresh": True},
    ]:
        run("library", payload=payload)
    for verb in ["remote-status", "remote-sync", "remote-folders", "remote-launch", "remote-forget", "prs"]:
        run("library", payload={"op": verb}, reject=True)
    print("Linux release CLI: 10 local operations passed, 6 remote verbs rejected", flush=True)
if os.getenv("LUAU_TESTS"):
    for test in ("test_offline_wsl.py", "test_dashboard.py"):
        subprocess.run(
            [sys.executable, "-I", root / "scripts" / test],
            env=dict(os.environ, TEST_INDEXER=str(binary)),
            check=True,
            timeout=45,
        )
if os.getenv("ENGINE_ROOT"):
    subprocess.run([sys.executable, "-I", root / "scripts/test_conductor.py"], check=True, timeout=90)
    subprocess.run([sys.executable, "-I", root / "scripts/test_team.py"], check=True, timeout=120)
else:
    print("Engine test skipped: set ENGINE_ROOT to an installed engine")
