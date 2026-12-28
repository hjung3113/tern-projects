"""Exercise the real board and window routes with synthetic Tern contexts."""

from pathlib import Path
import subprocess
import tempfile


def module(path):
    return "(function()\n" + (Path(__file__).resolve().parents[1] / path).read_text() + "\nend)()"


source = (
    r"""
local events, launches, commands, calls, choices = {}, {}, {}, {}, {}
local route, tick, state
local host = {kind="local",panes={4,5}}
local cx = {session={},agents={},layout={},hosts={}}
local rid=string.rep("a",24)
local wid=string.rep("b",24)
local row = {id=rid,cwd="/work",rev=2,step=1,count=2,task="fixture",kind="impl",history=1,
    phase="approve",next_step="review-a + review-b",workers={{id=wid,role="impl",status="done",start=1,["end"]=62,verdict="DONE"}}}
local cli={}
function cli.conductor(q,cb)
    table.insert(calls,q)
    if q.action=="board" then cb({runs={row}})
    elseif q.action=="advance" then cb({id=rid,cwd="/work",tokens={wid,string.rep("e",24)}})
    elseif q.action=="report" then cb({body="Verdict: DONE"})
    elseif q.action=="options" then cb({cwd="/work",items={{label="impl",detail="impl > review"}}})
    elseif q.action=="create" then cb({id=rid,cwd="/work",tokens={wid}})
    else error("unhandled request") end
end
local tern={
    ui={el=function(k,p,kids) return {k=k,p=p,kids=kids or {}} end, col=function(kids) return {kids=kids} end},
    route={link=function(fn) route=fn end},
    json={encode=function(x) return x end,decode=function(x) return x end},
    timer=function(ms,fn) if ms==0 then fn(cx) else tick=fn end end,
    command=function(s) commands[s.id]=s.run end,
    log={error=error}
}
local fmt={pct=function(s)return s end,unpct=function(s)return s end}
local function require(id)
    if id=="./wsl" then return {linux=function(p)return p end,windows=function(p)return p end} end
    if id:match("fmt$") then return fmt end
    if id:match("cli$") then return cli end
    error(id)
end
local board = """
    + module("blocks/board.luau")
    + """
local window = """
    + module("lib/conductor.luau")
    + r"""
function cx.hosts:current() return host end
function cx.session:panes() return {{pane=4,tab=1,block="tern-projects.board"},{pane=5,tab=1,cwd="/work"}} end
function cx.session:focused() return 4 end
function cx.session:event(id,e) assert(id==4); board.event(state,e,cx) end
function cx.agents:list() return {{pane=5,state="working",command="omp",cwd="/work"},{pane=18,state="idle",cwd="/other"}} end
function cx:render() end
function cx:open(url) route({url=url,pane=4},cx) end
function cx:window_key() return "A" end
function cx:toast(level,title) table.insert(events,title) end
function cx:pick(spec) return {next=function(_,cb) cb(spec.items[table.remove(choices,1)],nil,self) end} end
function cx:prompt(spec) return {next=function(_,cb) cb("Task $(echo BAD)",nil,self) end} end
function cx.layout:new_tab(opts,reveal)
    assert(reveal.focus==false and opts.cwd=="/work")
    assert(not opts.command:find("BAD") and opts.command:match(" run %x+ %x+$"))
    table.insert(launches,opts)
    return #launches
end
local function click(act) board.event(state,{ev="action",act=act},cx) end
local function collect(root,out)
    if root.p and root.p.text then table.insert(out,root.p.text) end
    for _,child in root.kids do collect(child,out) end
    return table.concat(out," ")
end
window.start()
state=board.init(cx,{"/work"},nil)
tick(cx)
assert(#state.agents==1 and state.agents[1].pane==5)
local rendered=collect(board.view(state).main,{})
assert(rendered:find("리뷰 승인") and rendered:find("00:01:01") and rendered:find("fixture"))
row.workers[1].status="running"
row.workers[1].report_bytes=80
row.workers[1].report_time=os.time()
assert(collect(board.view(state).main,{}):find("초안 80 B"))
row.workers[1].status="done"
click("report:"..rid..":2:"..wid)
assert(state.report=="Verdict: DONE")
click("dismiss")
assert(not state.report)
choices={1}
click("advance:"..rid..":2:")
assert(#launches==0)
choices={2}
click("advance:"..rid..":2:")
assert(#launches==2)
click("advance:"..rid..":1:")
assert(#launches==2 and events[1]=="Workflow changed")
choices={1,2}
click("start")
assert(#launches==3)
host.kind="remote"
local n=#calls
click("start")
tick(cx)
assert(#calls==n)
board.unmount(state)
print("Dashboard: render, active timer, local scope, task isolation, consent, parallel dispatch, stale actions passed")
"""
)
with tempfile.TemporaryDirectory() as d:
    fixture = Path(d) / "board-test.luau"
    fixture.write_text(source)
    subprocess.run(["luau", fixture], check=True)
