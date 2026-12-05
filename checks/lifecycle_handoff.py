"""让真实 Mike 与 Alex 在两处中断后接续同一项派工。只修改版本联调项目的测试文案。"""
import argparse
import json
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


def verify(origin,stack):
    if urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
        raise ValueError("仅接受本机联调地址")
    published = subprocess.check_output(["docker","port",stack+"-gateway-1","80/tcp"],text=True)
    assert any(int(line.rsplit(":",1)[1])==urlsplit(origin).port for line in published.splitlines())
    def api(path,body=None):
        data=json.dumps(body).encode() if body is not None else None
        with urlopen(Request(origin+path,data=data,headers={"Content-Type":"application/json"}),timeout=10) as response:
            return json.load(response)
    def wait(fn):
        limit=time.monotonic()+300
        while time.monotonic()<limit:
            state=api("/api/project")
            if state["execution"]["active"] and state["execution"]["active"]["status"]=="failed":
                raise AssertionError(state["messages"][-1]["text"])
            value=fn(state)
            if value: return value
            time.sleep(.25)
        raise TimeoutError("等待本轮真实交接超时")
    before=api("/api/project")["execution"]
    assert not before["active"] and not before["queue"] and not before["paused"]
    base=before["version"]
    original=api(f"/api/versions/{base}")["files"]
    assert "版本联调" in original.get("src/App.tsx",""),"请选择已有版本联调样例的独立项目"
    marker="版本联调·接续"+uuid4().hex[:6]
    ask=api("/api/messages",{"text":f"@Mike 请正式派工给 Alex，在现有测试作品中仅将 src/App.tsx 的 title 字符串替换为「{marker}」，保留数字和点击交互。请由 Alex 交付确切版本，Mike 看该版本的检查证据并验收。","operation_id":str(uuid4()),"team":True})
    run=ask["run_id"]
    def event(state,kind):
        return next((m for m in state["messages"] if m["run_id"]==run and m["kind"]==kind),None)
    def interrupt(label,restart_agent=False):
        subprocess.run(["docker","restart","-t","1",stack+"-api-1"],capture_output=True,check=True)
        if restart_agent:
            subprocess.run(["docker","restart","-t","1",stack+"-agent-1"],capture_output=True,check=True)
        for _ in range(80):
            try:
                active=api("/api/project")["execution"]["active"]
                if active and active["id"]==run and active["status"]=="interrupted": break
            except OSError:
                pass
            time.sleep(.25)
        else: raise AssertionError("中断位置未持久化："+label)
        api(f"/api/runs/{run}/resume",{})
        print(label+" · 已在同一轮继续",flush=True)
    first=wait(lambda d:event(d,"handoff"))
    task=first["task_id"]
    interrupt(f"任务 #{task} 已派出")
    delivery=wait(lambda d:event(d,"delivery"))
    assert delivery["task_id"]==task and delivery["version"]>base
    interrupt(f"V{delivery['version']} 已交付",restart_agent=True)
    finished=wait(lambda d:d if not d["execution"]["active"] and event(d,"reply") else None)
    messages=[m for m in finished["messages"] if m["run_id"]==run]
    for kind in ("handoff","delivery","version","reply"):
        assert sum(m["kind"]==kind for m in messages)==1,(kind,messages)
    tasks=[t for t in finished["execution"]["tasks"] if t["run_id"]==run]
    assert len(tasks)==1 and tasks[0]["id"]==task and tasks[0]["status"]=="accepted",tasks
    saved=api("/api/versions/"+str(delivery["version"]))
    assert saved["parent"]==base and marker in saved["files"]["src/App.tsx"]
    assert [f for f in saved["files"] if saved["files"][f]!=original.get(f)]==["src/App.tsx"]
    api("/api/queue",{"action":"play","operation_id":str(uuid4())})
    print(f"PASS 两次服务重启后只有一次派工、一次交付和一次版本写入，Mike 已验收 V{delivery['version']}",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--stack",required=True)
    args=parser.parse_args()
    verify(args.origin,args.stack)
