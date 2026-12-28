"""Exercise the actual Luau modules with local Tern and WSL fixtures."""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)


def module(name):
    return "(function()\n" + Path(f"lib/{name}.luau").read_text() + "\nend)()"


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    script = base / "actions.luau"
    script.write_text("""
local config = {distro="Ubuntu-24.04",home="/home/test",path="/usr/bin"}
local commands, tabs, choices, agents = {}, {}, {}, {}
local localHost = {kind="local",panes={42}}
local cx = {hosts={},agents={},layout={}}
local tern = {runtime={os="windows"}}
function tern.command(spec) commands[spec.id]=spec.run end
function tern.timer(delay, cb) cb(cx) end
function cx.hosts:current() return localHost end
function cx:window_key() return "win" end
function cx:toast(level,msg) self.result=msg end
function cx.agents:list() return agents end
function cx.agents:interrupt(id) cx.stopped=id end
function cx.agents:try_ask(id,msg) cx.sent=msg; return {status="accepted"} end
function cx.layout:tab(tab) table.insert(tabs,tab); return 1 end
function cx:pick(spec)
    local which=table.remove(choices,1)
    return {next=function(_,cb)
        if which=="switch" then agents[1].pid=100; which=2 end
        cb(spec.items[which],nil,self)
    end}
end
function cx:prompt(spec) return {next=function(_,cb) cb(spec.value.."test",nil,self) end} end
local cli = {}
function cli.request(payload,cb)
    if payload.action=="layout" then
        assert(payload.cwd=="/work")
        cb({root="/work",tabs={{split="right",panes={{cwd="/work"},{cwd="/work/sub",command="omp"}}}}})
    elseif payload.action=="skills" then
        cb({items={{label="review",detail="~/.agents/skills/review/SKILL.md"}}})
    else error("unexpected request") end
end
local modules = {["./wsl-settings"]=config, ["./cli"]=cli, ["./open-chats"]={}}
local function require(id) return assert(modules[id],id) end
local w = """ + module("wsl") + """
modules["./wsl"]=w
local backend = """ + module("backend") + """
local tools = """ + module("local-tools") + r"""
for _,path in {"/home/dev/프로젝트 A", "/mnt/c/Program Files", "/"} do
    assert(w.linux(w.windows(path))==path)
end
assert(w.linux([[\\wsl$\ubuntu-24.04\work]])=="/work")
assert(w.linux([[\\?\UNC\wsl.localhost\Ubuntu-24.04\work]])=="/work")
assert(w.linux([[\\?\D:\work]])=="/mnt/d/work")
assert(w.linux([[\\server\share\doc]])=="")
assert(w.linux([[\\wsl$\Ubuntu\work]])=="")
assert(w.linux("relative")=="")
assert(w.linux("/a/../b")=="")
assert(w.windows("/a/../b")=="")
backend.ensure(function(exe,err)
    assert(not err and exe==[[C:\Windows\System32\wsl.exe]])
    local args = backend.argv(exe)
    assert(args[3]==config.distro and args[6]=="--exec" and args[7]=="/usr/bin/env")
    assert(args[#args]=="/home/test/.local/share/tern-projects/index.sqlite")
    local bridge=backend.argv(exe,true)
    assert(bridge[#bridge-1]=="-I" and bridge[#bridge]=="/home/test/.local/lib/tern-projects/conductor_bridge.py")
end)
tools.start()
choices={1}
tools.layout(cx,"/work")
assert(#tabs==0)
choices={2}
tools.layout(cx,"/work")
assert(#tabs==1 and tabs[1].split=="right")
assert(tabs[1][2].launch.command=="omp" and w.linux(tabs[1][2].cwd)=="/work/sub")
agents={{pane=42,state="idle",cwd="/work",pid=1,command="omp"}}
choices={1,3,1}
commands["manage-agents"](cx)
assert(not cx.stopped)
choices={1,3,"switch"}
commands["manage-agents"](cx)
assert(not cx.stopped and cx.result=="Agent changed")
choices={1,3,2}
commands["manage-agents"](cx)
assert(cx.stopped==42)
choices={1,1,2}
commands.skills(cx)
assert(cx.sent:find("review/SKILL.md",1,true))
cx.stopped=nil
localHost.kind="remote"
commands["manage-agents"](cx)
assert(not cx.stopped)
print("WSL paths, launcher, layout consent, agent revalidation and skills passed")
""", encoding="utf8")
    subprocess.run(["luau", script], check=True)

    # Match a Windows plugin directory and a local-copy install without using a real Tern instance.
    (base / "plugins").mkdir()
    for name, body in {
        "tern": r"""
if [ "$2" = dir ]; then echo 'C:\Plugins'; exit; fi
test "$2" = install
shift 2
if [ "${1:-}" = --force ]; then shift; fi
test "$#" = 1
test ! -d "$1/.git"
test ! -d "$1/indexer"
cp -R "$1" "$HOME/plugins/"
""",
        "wslpath": 'if [ "$1" = -u ]; then echo "$HOME/plugins"; else echo "$2"; fi',
        "indexer": """test "$3" = library
grep -q 'local-tools'
echo '{"backend":"offline-wsl","protocol":1}'""",
    }.items():
        f = base / name
        f.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        f.chmod(0o700)
    env = dict(os.environ, HOME=tmp, WSL_DISTRO_NAME="Ubuntu-24.04",
               PATH=f"{tmp}:/usr/bin:/bin:/mnt/c/example", TERN_PROJECTS_BINARY=os.environ.get("TEST_INDEXER",str(base / "indexer")))
    cmd = ["bash", "scripts/install-wsl.sh"]
    subprocess.run(cmd, env=env, check=True)
    subprocess.run(cmd + ["--check"], env=env, check=True)
    assert subprocess.run(cmd, env=env, capture_output=True).returncode != 0
    generated = (base / "plugins/tern-projects/lib/wsl-settings.luau").read_text()
    assert "Ubuntu-24.04" in generated and "/mnt/c/example" not in generated
    print("Local installer staging, protocol check and overwrite protection passed")
