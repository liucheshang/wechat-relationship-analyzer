# -*- coding: utf-8 -*-
"""参数化本地 7B 语义判定（Ollama HTTP，纯标准库，枚举 + 编号回填防幻觉）。

用法：
  python chatkit.py semantic --in out/demo/standard_messages.json --out out/demo/semantic --task conflict
  python chatkit.py semantic --in ... --out ... --task conflict --dry-run   # 仅生成切片，不调用模型
  python chatkit.py semantic --in ... --out ... --task irony --host http://127.0.0.1:11434 --model qwen2.5:7b

设计沿用本地全链路验证过的「固定指令前缀 + Q 编号 + 仅输出枚举与编号 + 逐字回填校验」口径；
所有路径、模型、主机、窗口大小均由参数传入，不写死账号、场次或盘符。
结果写入独立 --out 目录，不覆盖任何历史 verdicts。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b"

CONFLICT_HEAD = """你是聊天语料标注员。下面是原始消息，按 Q 编号。
只依据原话做两个正交维度的判定，不推测未出现的事实，不输出任何解释文字。

维度一 intent（关系终结类话语的意图，五选一）：
  真实分手意图 / 试探性威胁 / 情绪宣泄 / 撒娇求关注 / 无法判断
  ★ 若证据中没有明确结束关系或断联措辞，严禁填真实分手意图或试探性威胁

维度二 boundary_violation（越界类型，六选一）：
  脏话 / 威胁 / 冷处理 / 翻旧账 / 人身否定 / 无
  ★ 只选最突出的一种；无对应原话则填「无」

输出要求：
- intent_evidence / boundary_evidence：只填真实存在的 Qxx 编号字符串，各 1–4 个；禁止方括号、禁止整句原话
- ★ 当 boundary_violation=无 时，boundary_evidence 必须填 []；无分手措辞时 intent_evidence 填 []
- confidence：高 / 中 / 低
- 只输出 JSON，不要任何解释、理由或自由文本字段

原始消息：
"""

IRONY_HEAD = """你是聊天语料标注员。下面是聊天中的候选句及前后文，按 S 编号。
判断「本句」是否真的在使用反讽，标准从严：
  a) 字面夸奖/客气/同意，但前后文有明显争吵、不满或冷淡，真实意思与字面相反
  b) 戏仿公文或敬语腔
  c) 单独的「呵呵」「随便你」「行吧」「好好好」且前后文明显不满或冷战
日常夸人、随口网络用语、习惯性「好吧」「对不起」算「字面」（玩笑不等于反讽）；
前后文不足以判断算「含糊」。
只输出 JSON：{"irony_ids":["S01"],"unsure_ids":["S02"]}，编号必须来自列表，不得编造，宁可少列。

候选句：
"""

INTENTS = {"真实分手意图", "试探性威胁", "情绪宣泄", "撒娇求关注", "无法判断"}
BOUNDARIES = {"脏话", "威胁", "冷处理", "翻旧账", "人身否定", "无"}
CONFIDENCES = {"高", "中", "低"}
IRONY_LEX = re.compile(r"随便你|行吧|好好好|呵呵|你真行|说得对|顺颂|此致|敬上|久仰|算了|随便|真行|厉害了")


def display_text(m):
    v = m.get("voice_text") or ""
    c = m.get("content") or ""
    if v and c.strip() in ("[语音]", "[语音] ", ""):
        return "[语音] " + v
    return (c + (" " + v if v else "")).strip()


def build_slices(msgs, window=12, stride=6, max_slices=200):
    """按时间滑窗切出编号对话片段，附带 manifest 供逐字回填校验。"""
    slices = []
    n = len(msgs)
    if n == 0:
        return slices
    for start in range(0, n, stride):
        chunk = msgs[start:start + window]
        if len(chunk) < 2:
            break
        lines, man = [], {}
        for i, m in enumerate(chunk, 1):
            qid = "Q%02d" % i
            who = "我" if m["is_self"] else "TA"
            txt = re.sub(r"\s+", " ", display_text(m)).strip()[:90]
            lines.append("[%s] %s %s: %s" % (qid, m["hm"], who, txt))
            man[qid] = {"ts": m["ts"], "day": m["day"], "time": m["hm"],
                        "sender": who, "content": display_text(m),
                        "voice": bool(m.get("voice_text"))}
        slices.append({"slice_id": "S%03d" % (len(slices) + 1),
                       "start": start, "end": start + len(chunk) - 1,
                       "day": chunk[0]["day"], "lines": lines, "manifest": man})
        if len(slices) >= max_slices:
            break
    return slices


def build_irony_candidates(msgs, max_items=200):
    """词表粗筛反讽候选，附前一句与后一句（15 分钟内）。"""
    rows = [{"i": i, "ts": m["ts"], "day": m["day"], "hm": m["hm"],
             "who": "我" if m["is_self"] else "TA",
             "text": re.sub(r"\s+", " ", display_text(m)).strip(),
             "voice": bool(m.get("voice_text"))}
            for i, m in enumerate(msgs) if display_text(m).strip()]
    out = []
    for k, r in enumerate(rows):
        if not IRONY_LEX.search(r["text"]):
            continue
        prev = rows[k - 1] if k > 0 and r["ts"] - rows[k - 1]["ts"] <= 900 else None
        nxt = rows[k + 1] if k + 1 < len(rows) and rows[k + 1]["ts"] - r["ts"] <= 900 else None
        fmt = lambda x: ("%s %s: %s" % (x["day"][5:], x["who"], x["text"][:70])) if x else "（无）"
        out.append({"cand_id": "S%02d" % (len(out) + 1), "row": r,
                    "line": "[%s] 本句 %s %s: %s\n      前:%s\n      后:%s" %
                            ("S%02d" % (len(out) + 1), r["day"][5:], r["who"], r["text"][:110],
                             fmt(prev), fmt(nxt))})
        if len(out) >= max_items:
            break
    return out


def call_ollama(host, model, prompt, timeout=180):
    data = json.dumps({"model": model, "prompt": prompt, "stream": False,
                       "format": "json", "options": {"temperature": 0}}).encode("utf-8")
    req = urllib.request.Request(host.rstrip("/") + "/api/generate", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        obj = json.loads(r.read().decode("utf-8"))
    return obj.get("response", "")


def extract_json(raw):
    m = re.search(r"\{[\s\S]*\}", raw or "")
    if not m:
        raise ValueError("模型输出不含 JSON")
    return json.loads(m.group(0))


def validate_conflict(obj, s):
    man = s["manifest"]
    v = obj.get("validated", {})
    intent = obj.get("intent") or v.get("intent")
    boundary = obj.get("boundary_violation") or v.get("boundary_violation")
    ie = obj.get("intent_evidence") or []
    be = obj.get("boundary_evidence") or []
    if isinstance(ie, str):
        ie = re.findall(r"Q\d{2}", ie)
    if isinstance(be, str):
        be = re.findall(r"Q\d{2}", be)
    ie = sorted(set(x for x in ie if x in man))
    be = sorted(set(x for x in be if x in man))
    if intent not in INTENTS or boundary not in BOUNDARIES:
        return {"status": "校验失败", "errors": ["枚举值不在封闭集合内"]}
    if intent in ("真实分手意图", "试探性威胁") and not ie:
        return {"status": "未定性（语义证据不足）", "errors": []}
    if boundary != "无" and not be:
        return {"status": "未定性（语义证据不足）", "errors": []}
    if boundary == "无":
        be = []
    return {"status": "已定性", "validated": {
        "intent": intent, "boundary_violation": boundary,
        "intent_evidence": ie, "boundary_evidence": be,
        "confidence": obj.get("confidence") if obj.get("confidence") in CONFIDENCES else "低"}}


def run(task, msgs, out_dir, host, model, dry_run=False, max_items=200, resume=True):
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    out_path = os.path.join(out_dir, "verdicts_%s.json" % task)
    old = json.load(open(out_path, encoding="utf-8")) if (resume and os.path.isfile(out_path)) else {}
    done = old if isinstance(old, dict) else {}
    # 兼容历史文件中多层嵌套的 items 包装，逐层打开直到拿到 {id: verdict}
    while "meta" in done and isinstance(done.get("items"), dict):
        done = done["items"]
    done = {k: v for k, v in done.items() if isinstance(v, dict) and "status" in v}
    if task == "conflict":
        slices = build_slices(msgs, max_slices=max_items)
        items = [{"id": s["slice_id"], "prompt": CONFLICT_HEAD + "\n".join(s["lines"]),
                  "meta": {"day": s["day"], "manifest": s["manifest"]}} for s in slices]
        validator = lambda obj, it: validate_conflict(obj, {"manifest": it["meta"]["manifest"]})
    elif task == "irony":
        cands = build_irony_candidates(msgs, max_items=max_items)
        items = [{"id": c["cand_id"], "prompt": IRONY_HEAD + c["line"],
                  "meta": {"row": c["row"], "line": c["line"]}} for c in cands]
        def validator(obj, it):
            ids = set(x for x in (obj.get("irony_ids") or []) if isinstance(x, str))
            un = set(x for x in (obj.get("unsure_ids") or []) if isinstance(x, str)) - ids
            return {"status": "已定性", "label": "反讽" if it["id"] in ids else
                    ("含糊" if it["id"] in un else "字面"), "id": it["id"]}
    else:
        raise SystemExit("不支持的 task: %s（可选 conflict / irony）" % task)

    todo = [it for it in items if it["id"] not in done or done[it["id"]].get("status") == "调用失败"]
    print("[%s] 候选 %d | 待判 %d | 已有 %d | dry_run=%s" %
          (task, len(items), len(todo), len(done), dry_run), flush=True)
    if dry_run:
        with open(os.path.join(out_dir, "slices_%s.json" % task), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        print("已写出切片（未调用模型）-> %s" % os.path.join(out_dir, "slices_%s.json" % task))
        return {"task": task, "candidates": len(items), "dry_run": True}

    for i, it in enumerate(todo, 1):
        try:
            raw = call_ollama(host, model, it["prompt"])
            res = validator(extract_json(raw), it)
            res["raw"] = raw
        except Exception as e:
            res = {"status": "调用失败", "errors": [str(e)]}
        res.update({"id": it["id"], "meta": it["meta"]})
        done[it["id"]] = res
        if i % 2 == 0 or i == len(todo):
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump({"meta": {"task": task, "model": model, "host": host,
                                    "total": len(items), "done": len(done)},
                           "items": done}, f, ensure_ascii=False, indent=1)
        if i % 5 == 0 or i == len(todo):
            print("  进度 %d/%d | %s | %.0fs" %
                  (i, len(todo), dict(Counter(x["status"] for x in done.values())),
                   time.time() - t0), flush=True)
    print("完成 -> %s" % out_path, flush=True)
    return {"task": task, "candidates": len(items), "done": len(done), "output": out_path}


def main(argv=None):
    ap = argparse.ArgumentParser(description="chatkit 参数化 7B 语义判定")
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--task", choices=["conflict", "irony"], default="conflict")
    ap.add_argument("--host", default=os.environ.get("CHATKIT_OLLAMA_HOST", DEFAULT_HOST))
    ap.add_argument("--model", default=os.environ.get("CHATKIT_OLLAMA_MODEL", DEFAULT_MODEL))
    ap.add_argument("--max-items", type=int, default=200)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-resume", action="store_true")
    a = ap.parse_args(argv)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    import chatkit as K
    msgs, _ = K.normalize(K.load_any(a.inp))
    print(json.dumps(run(a.task, msgs, a.out, a.host, a.model, a.dry_run,
                         a.max_items, not a.no_resume), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
