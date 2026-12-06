"""从本地工作台收集意图评测证据。评分阶段可以只重读已有结果。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from workbench import Trial, Unfinished, local_url, request, write_json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def collect(args):
    if local_url(args.origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("请提供本地工作台主机")
    catalog = (HERE/"intents.json").read_bytes()
    cases = json.loads(catalog)
    if args.case:
        unknown = set(args.case)-{c["id"] for c in cases}
        if unknown:
            raise ValueError(f"不存在的意图：{unknown}")
        cases = [c for c in cases if c["id"] in args.case]
    runtime = request(args.origin+"/api/runtime")
    if not runtime.get("key_configured"):
        raise ValueError("工作台的 Agent 尚未配置模型密钥")
    path = args.out or ROOT/"artifacts"/"evals"/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6])
    path.mkdir(parents=True, exist_ok=False)
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    meta = {"started": datetime.now(timezone.utc).isoformat(), "commit": rev,
            "api": request(args.origin+"/api/health"), "runtime": runtime, "cases": [c["id"] for c in cases],
            "suite_sha256": hashlib.sha256(catalog).hexdigest(), "collector_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__), HERE/"workbench.py"]}}
    write_json(path/"run.json", meta)
    write_json(path/"intents.json", cases)
    print("取证目录", path, flush=True)

    def execute(case):
        start = time.monotonic()
        trial = Trial(case, args.origin, path/case["id"], args.chrome, args.timeout)
        status, error = "complete", None
        try:
            for step in case["steps"]:
                if "say" in step:
                    trial.say(step)
                else:
                    trial.operate(step)
            trial.finish()
        except Unfinished as exc:
            status, error = "incomplete", str(exc)
        except Exception as exc:
            status, error = "run_error", f"{type(exc).__name__}: {exc}"
        finally:
            if status != "complete":
                try:
                    trial.stop_pending()
                except Exception as exc:
                    trial.record("cleanup", {"error": str(exc)})
            trial.save()
        result = {"status": status, "error": error, "elapsed_s": round(time.monotonic()-start, 2)}
        write_json(trial.folder/"collection.json", result)
        print(case["id"], status, error or "", flush=True)
        return result

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(execute, cases))
    meta["finished"] = datetime.now(timezone.utc).isoformat()
    write_json(path/"run.json", meta)
    return int(any(row["status"] == "run_error" for row in results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="本地工作台，如 http://localhost:18080")
    parser.add_argument("--out", type=Path, help="新的运行目录")
    parser.add_argument("--case", action="append", help="仅执行指定场景，可重复")
    parser.add_argument("--chrome", help="本机 Chromium/Chrome 可执行文件")
    parser.add_argument("--timeout", type=int, default=360, help="单条消息超时秒数")
    parser.add_argument("--jobs", type=int, default=2, choices=(1, 2))
    raise SystemExit(collect(parser.parse_args()))
