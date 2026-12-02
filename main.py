"""Cross-check new capacity requirements against a synthetic firmware archive."""
import argparse
import ast
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
LABELS = {
    "reuse": "可沿用", "adapt": "需修改", "review": "待釐清", "gap": "缺少對應功能"
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def quantity(value):
    return type(value) is int and value >= 0


def records(folder, name, *, many=False):
    path = folder / (name + ".jsonl")
    rows = {}
    if not path.exists():
        return rows
    for line, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        record = json.loads(raw)
        key = record["feature"]
        record["source"] = f"{folder.name}/{path.name}:{line}"
        if many:
            rows.setdefault(key, []).append(record)
        elif key in rows:
            raise ValueError(f"duplicate feature {key} at {record['source']}")
        else:
            rows[key] = record
    return rows


def constants(folder):
    path = folder / "firmware.py"
    if not path.exists():
        return {}
    values = {}
    for stmt in ast.parse(path.read_text(encoding="utf-8")).body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        target = stmt.targets[0]
        if not isinstance(target, ast.Name):
            continue
        if target.id in values:
            raise ValueError(f"duplicate constant {target.id} in {path}")
        if isinstance(stmt.value, ast.Constant) and quantity(stmt.value.value):
            values[target.id] = {"symbol": target.id, "value": stmt.value.value,
                                 "source": f"{folder.name}/{path.name}:{stmt.lineno}"}
    return values


def load_archive(root):
    projects = []
    for path in sorted(root.glob("*/project.json")):
        folder = path.parent
        projects.append({
            "name": folder.name, "controller": read_json(path)["controller"],
            "requirements": records(folder, "requirements"), "spec": records(folder, "spec"),
            "code": constants(folder), "tests": records(folder, "validation"),
            "issues": records(folder, "issues", many=True),
        })
    if not projects:
        raise ValueError(f"no projects in {root}")
    return projects


def assess(project, req):
    key = req["feature"]
    spec = project["spec"].get(key)
    old = project["requirements"].get(key)
    test = project["tests"].get(key)
    code = project["code"].get(spec["symbol"]) if spec else None
    sources = {k: v for k, v in (("historical_requirement", old), ("spec", spec),
                                 ("firmware", code), ("validation", test)) if v}
    issues = project["issues"].get(key, [])
    if not sources and not issues:
        return None
    status = "review"
    if not (spec and code and test):
        reason = "規格、韌體常數或邊界測試紀錄不足。"
    elif spec["unit"] != req["unit"] or test["unit"] != req["unit"]:
        reason = "規格、測試與新需求的單位無法直接比對。"
    elif not all(quantity(n) for n in (spec["capacity"], test["accepted"], test["rejected"])):
        reason = "容量或測試邊界有無效數值。"
    elif test["result"] != "pass" or test["rejected"] != test["accepted"] + 1:
        reason = "缺少通過且相鄰的接受與拒絕邊界。"
    elif len({spec["capacity"], code["value"], test["accepted"]}) != 1:
        reason = (f"上限不一致：規格 {spec['capacity']}、韌體 {code['value']}、"
                  f"測試 {test['accepted']} {req['unit']}。")
    elif spec["capacity"] >= req["minimum"]:
        status = "reuse"
        reason = f"已交叉核對的上限 {spec['capacity']} {req['unit']} 足以涵蓋新需求。"
    else:
        status = "adapt"
        reason = f"現有上限 {spec['capacity']} {req['unit']}，需提高到 {req['minimum']}。"
    return {"project": project["name"], "status": status, "reason": reason,
            "evidence": sources, "issues": issues}


def analyze(request, projects):
    controller = request["controller"]
    if not isinstance(controller, str) or not controller.strip():
        raise ValueError("controller must be a non-empty string")
    selected = [p for p in projects if p["controller"] == controller]
    requirements = request["requirements"]
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("requirements must be a non-empty list")
    rows = []
    seen = set()
    for req in requirements:
        if not all(isinstance(req[k], str) and req[k].strip() for k in ("id", "feature", "unit")):
            raise ValueError("id, feature and unit must be non-empty strings")
        if req["id"] in seen or not quantity(req["minimum"]) or req["minimum"] == 0:
            raise ValueError(f"duplicate id or invalid minimum for {req['id']}")
        seen.add(req["id"])
        candidates = [hit for p in selected if (hit := assess(p, req)) is not None]
        # Prefer a proven reusable implementation, then an evidenced starting point.
        priority = {"reuse": 0, "adapt": 1, "review": 2}
        candidates.sort(key=lambda hit: (priority[hit["status"]], hit["project"]))
        if candidates:
            status, reason = candidates[0]["status"], candidates[0]["reason"]
        elif selected:
            status, reason = "gap", "已檢索同控制器專案，未找到此功能的歷史證據。"
        else:
            status, reason = "review", "資料庫沒有相同控制器的歷史專案。"
        rows.append({"requirement": req, "status": status, "reason": reason, "candidates": candidates})
    return {"controller": controller, "searched_projects": [p["name"] for p in selected],
            "excluded_projects": [p["name"] for p in projects if p["controller"] != controller],
            "rows": rows}


def recommendation(row):
    req = row["requirement"]
    feature = req["feature"]
    target = f"{req['minimum']} {req['unit']}"
    return {
        "reuse": f"沿用 {feature}，在新專案重跑 {target} 的驗收案例。",
        "adapt": f"檢查 {feature} 的限制與相依模組，修改後測試 {target} 及下一個邊界。",
        "review": f"先釐清「{row['reason']}」再判定 {feature} 能否沿用。",
        "gap": f"為 {feature} 補設計及 {target} 的驗收案例。"
    }[row["status"]]


def report(trace):
    lines = ["# 新需求與歷史專案比對", "", f"控制器 {trace['controller']}",
             f"已檢索 {', '.join(trace['searched_projects']) or '（無）'}", ""]
    for row in trace["rows"]:
        req = row["requirement"]
        lines += [f"## {req['id']} {req['feature']}｜{LABELS[row['status']]}", "",
                  f"需求為至少 {req['minimum']} {req['unit']}。{row['reason']}",
                  "", recommendation(row), ""]
        for candidate in row["candidates"]:
            lines.append(f"- {candidate['project']}（{LABELS[candidate['status']]}） {candidate['reason']}")
            for kind, record in candidate["evidence"].items():
                lines.append(f"  - {kind} `{record['source']}`")
            for issue in candidate["issues"]:
                lines.append(f"  - {issue['id']} {issue['symptom']} {issue['resolution']} "
                             f"(`{issue['source']}`)")
        lines.append("")
    return "\n".join(lines)


def model_note(model, trace):
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("set OPENAI_API_KEY to generate an OpenAI review note")
    payload = {
        "model": model,
        "instructions": ("請用繁體中文替工程師撰寫簡短審查筆記。依需求 ID 說明風險，"
                         "引用輸入證據的檔名與行號，保留既有分類。"),
        "input": json.dumps(trace, ensure_ascii=False),
        "store": False,
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ValueError(f"OpenAI request failed (HTTP {exc.code})") from exc
    if result.get("status") != "completed":
        raise ValueError(f"OpenAI response status: {result.get('status', 'unknown')}")
    parts = [part["text"] for item in result.get("output", []) if item.get("type") == "message"
             for part in item.get("content", []) if part.get("type") == "output_text"]
    note = "\n".join(parts).strip()
    if not note:
        raise ValueError("OpenAI returned no review text")
    return note


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, default=ROOT / "examples/new_requirements.json")
    parser.add_argument("--archive", type=Path, default=ROOT / "archive")
    parser.add_argument("--out", type=Path, default=ROOT / "output")
    parser.add_argument("--model", help="OpenAI model for a supplemental review note (e.g. gpt-4.1-mini)")
    args = parser.parse_args()
    trace = analyze(read_json(args.requirements), load_archive(args.archive))
    note = model_note(args.model, trace) if args.model else None
    args.out.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=args.out))
    (out / "trace.json").write_text(json.dumps(trace, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "matrix.md").write_text(report(trace), encoding="utf-8")
    if note:
        (out / "model-note.md").write_text(note + "\n", encoding="utf-8")
    for status, count in Counter(row["status"] for row in trace["rows"]).items():
        print(f"{LABELS[status]} {count}")
    print(out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, SyntaxError, TypeError) as exc:
        sys.exit(f"PJ9: {exc}")
