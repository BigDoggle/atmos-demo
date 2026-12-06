"""调用独立 DeepSeek 会话评分。可对同一批本地证据重复评分，无需重跑工作台。"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
LABELS = {"pass": "通过", "fail": "失败", "insufficient": "证据不足",
          "run_error": "运行错误", "judge_error": "评分错误"}
PROMPT = (HERE/"judge-prompt.txt").read_text(encoding="utf8")
ENDPOINT = "https://api.deepseek.com/chat/completions"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def packet(goal, criteria, evidence):
    return {"goal": goal, "criteria": [{"id": f"Q{i}", "criterion": q} for i, q in enumerate(criteria, 1)],
            "evidence": evidence}


def project_packet(case, trace):
    evidence = {}
    for ref, item in trace["evidence"].items():
        if ref.startswith("T") and ref[1:].isdigit():
            for m in item:
                if m["kind"] in {"status", "progress", "thinking", "reasoning"}:
                    continue
                evidence[f"{ref}:M{m['id']}"] = {k: m[k]
                                                 for k in ("author", "kind", "text", "version", "task_id")}
        else:
            evidence[ref] = item
    # 只发本次公开对话与合成项目证据，不发 Pi 会话、私有推理或环境配置。
    clipped = {}
    for ref, value in evidence.items():
        text = json.dumps(value, ensure_ascii=False)
        clipped[ref] = value if len(text) <= 6000 else text[:4500]+"…〔中段已截取〕…"+text[-1400:]
    goal = [step.get("say") or step for step in case["steps"]]
    return packet(goal, case["rubric"], clipped)


def validate(items, data):
    if not isinstance(items, list) or len(items) != len(data["criteria"]):
        raise ValueError("评分项数量不匹配")
    for item, spec in zip(items, data["criteria"]):
        if not isinstance(item, dict) or item.get("id") != spec["id"] or item.get("status") not in ("pass", "fail", "insufficient"):
            raise ValueError("评分项标识或结果无效")
        refs = item.get("refs")
        if not isinstance(refs, list) or not all(isinstance(ref, str) and ref in data["evidence"] for ref in refs):
            raise ValueError("引用了不存在的证据")
        if (item["status"] != "insufficient" and not refs) or not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise ValueError("缺少判定理由或证据")
    return items


def judge(data, model, key):
    payload = {"model": model, "temperature": 0, "thinking": {"type": "disabled"},
               "response_format": {"type": "json_object"}, "max_tokens": 1600,
               "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]}
    req = Request(ENDPOINT, json.dumps(payload).encode(), headers={
                  "Authorization": "Bearer "+key, "Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=75) as res:
                answer = json.load(res)
            msg = answer["choices"][0]
            if msg.get("finish_reason") == "length":
                raise ValueError("评分响应被截断")
            items = validate(json.loads(msg["message"]["content"])["items"], data)
            return {"items": items, "model": answer.get("model", model), "usage": answer.get("usage", {})}
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"评分服务 HTTP {exc.code}") from None
            time.sleep(2**attempt)


def verdict(checks, items):
    statuses = [c["status"] for c in checks+items]
    if "fail" in statuses:
        return "fail"
    if "insufficient" in statuses or not statuses:
        return "insufficient"
    return "pass"


def calibrate(out, model, key):
    results = []
    for sample in read(HERE/"calibration.json"):
        data = packet(sample["goal"], sample["rubric"], sample["evidence"])
        # 参考标签、样本来源和用例名均不进入裁判输入。
        row = {"id": sample["id"], "expected": sample["expected"], "source": sample["source"]}
        try:
            row.update(judge(data, model, key))
            row["agrees"] = [i["status"] for i in row["items"]] == row["expected"]
        except Exception as exc:
            row.update(agrees=False, error=str(exc))
        results.append(row)
        save(out/"calibration.json", results)
    return results


def score(case, run, out, model, key):
    folder = run/case["id"]
    result = {"id": case["id"], "title": case["title"], "group": case["group"], "items": [], "checks": []}
    try:
        status = read(folder/"collection.json")
        trace = read(folder/"trace.json")
        result.update(checks=trace["checks"], elapsed_s=status["elapsed_s"], error=status["error"])
        result["screenshots"] = [v["image"] for v in trace["evidence"].values()
                                 if isinstance(v, dict) and v.get("image") and (folder/v["image"]).is_file()]
        if status["status"] == "run_error":
            result["status"] = "run_error"
        elif status["status"] == "incomplete":
            result["status"] = "fail" if any(
                c["status"] == "fail" for c in trace["checks"]) else "insufficient"
        else:
            data = project_packet(case, trace)
            save(out/(case["id"]+".input.json"), data)
            try:
                result.update(judge(data, model, key))
                result["status"] = verdict(trace["checks"], result["items"])
            except Exception as exc:
                result.update(status="fail" if any(c["status"] == "fail" for c in trace["checks"])
                              else "judge_error", error=str(exc))
    except (OSError, KeyError, ValueError) as exc:
        result.update(status="run_error", error=f"运行记录不可用：{exc}")
    save(out/(case["id"]+".json"), result)
    print(case["id"], LABELS[result["status"]], flush=True)
    return result


def report(out, meta, calibration, results):
    counts = Counter(r["status"] for r in results)
    agrees = sum(r["agrees"] for r in calibration)
    summary = {"meta": meta, "calibration": {"agreed": agrees, "total": len(calibration)},
               "counts": dict(counts), "cases": results}
    save(out/"report.json", summary)
    lines = ["# AtomsDemo 本地意图评测", "", f"工作台模型 `{meta['runtime']['model']}` · 评分模型 `{meta['judge_model']}` · Git `{meta['commit'][:12]}`",
             "", f"校准样本符合预设标签 {agrees}/{len(calibration)}。正式场景通过 {counts['pass']}/{len(results)}。"]
    if agrees < len(calibration):
        lines.extend(["", "本次裁判校准存在分歧，语义判定需要复核。"])
    lines.extend(["", "| 类别 | 场景 | 结果 | 依据 |", "| --- | --- | --- | --- |"])
    for r in results:
        case = r["id"]
        blockers = [c["criterion"] for c in r["checks"] if c["status"] == "fail"]
        notes = blockers+[i["reason"]
                          for i in r["items"] if i["status"] != "pass"] or [r.get("error") or "逐项检查通过"]
        short = "；".join(notes).replace("|", "／").replace("\n", " ")[:230]
        lines.append(
            f"| {r['group']} | {r['title']} | {LABELS[r['status']]} | {short} · [判定]({case}.json) · [原始记录](../../{case}/trace.json) |")
    lines.extend(["", "## 视觉观察（单独复核）", "",
                  "以下为独立浏览器实拍。截图用于查看布局、层次和可读性，美观度不参与功能通过率。"])
    for r in results:
        if r.get("screenshots"):
            links = " · ".join(f"[{name}](../../{r['id']}/{name})" for name in r["screenshots"])
            lines.append(f"\n- {r['title']}　{links}")
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf8")


def main(args):
    key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("API_KEY_DEEPSEEK")
    if not key:
        raise ValueError("评分进程缺少 DEEPSEEK_API_KEY")
    run = args.run.resolve()
    meta = read(run/"run.json")
    if not args.calibrate_only and "finished" not in meta:
        raise ValueError("取证尚未结束；请等待收集完成")
    out = run/"grades"/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6])
    out.mkdir(parents=True)
    meta = {**meta, "graded_at": datetime.now(timezone.utc).isoformat(), "judge_model": args.model,
            "prompt_sha256": fingerprint(PROMPT.encode()), "grader_sha256": fingerprint(Path(__file__).read_bytes()),
            "calibration_sha256": fingerprint((HERE/"calibration.json").read_bytes())}
    (out/"judge-prompt.txt").write_text(PROMPT, encoding="utf8")
    save(out/"metadata.json", meta)
    calibration = calibrate(out, args.model, key)
    print("校准", sum(r["agrees"] for r in calibration), "/", len(calibration), out, flush=True)
    if args.calibrate_only:
        return int(not all(r["agrees"] for r in calibration))
    cases = read(run/"intents.json")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda c: score(c, run, out, args.model, key), cases))
    report(out, meta, calibration, results)
    return int(not all(r["agrees"] for r in calibration) or any(r["status"] != "pass" for r in results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="collect.py 的运行目录")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--calibrate-only", action="store_true")
    raise SystemExit(main(parser.parse_args()))
