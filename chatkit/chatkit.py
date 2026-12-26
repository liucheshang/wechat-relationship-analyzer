# -*- coding: utf-8 -*-
"""
chatkit —— 聊天记录提取与分析 · 可复刻单入口（纯 Python 标准库）

设计目标：任何 AI 工具或任何人，拿到本目录后只需读 SKILL.md，
一条命令即可完成「导入 → 分析 → 检索 → 导出」，无需硬编码路径。

用法：
  python chatkit.py doctor
  python chatkit.py run --profile quick --in <聊天记录文件> --out <输出目录>
  python chatkit.py run --profile voice --in <含语音转写的文件>
  python chatkit.py search --q "排便日志" --ctx 5
  python chatkit.py export --q "排便日志" --ctx 10 > records.tsv

所有路径均相对本脚本所在目录或 --out 指定目录；不读取密钥、不联网。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(ROOT, "engine", "analyze.py")
DEEP = os.path.join(ROOT, "deep")
DEFAULT_OUT = os.path.join(ROOT, "out")
SCHEMA_VERSION = "1.0"

KEY_TS = ["ts", "timestamp", "time", "createTime", "create_time", "msgTime",
          "msg_time", "date", "datetime", "sendTime", "send_time"]
KEY_SELF = ["is_self", "isSelf", "is_me", "isMe", "self", "sender", "from_me",
            "fromMe", "me", "who", "speaker", "role", "direction", "owner"]
KEY_TEXT = ["content", "text", "msg", "message", "strContent", "str_content",
            "body", "value", "msgText", "msg_text", "pure_text"]
KEY_TYPE = ["msg_type", "msgType", "type", "msgTypeName", "mtype", "chat_type"]
KEY_SENDER = ["sender", "speaker", "who", "from", "nickname", "name", "user"]
KEY_VOICE = ["voice_text", "transcript", "asr_text", "speech_text"]
KEY_SVR = ["server_id", "svr_id", "msg_id", "id"]

TRUE_SET = {"true", "1", "yes", "y", "me", "self", "我", "自己", "mine", "out", "发送", "己方"}
FALSE_SET = {"false", "0", "no", "n", "other", "ta", "她", "他", "对方", "in", "接收", "另一方"}


# ---------------------------------------------------------------------------
# 归一化：任意常见导出 -> 统一标准消息
# ---------------------------------------------------------------------------
def dig(m, keys, default=None):
    if not isinstance(m, dict):
        return default
    low = {str(k).lower(): v for k, v in m.items()}
    for k in keys:
        if k.lower() in low and low[k.lower()] not in (None, ""):
            return low[k.lower()]
    return default


def norm_ts(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        if x > 1e14:
            return x / 1e9
        if x > 1e11:
            return x / 1e3
        return x
    s = str(v).strip()
    if not s:
        return None
    if s.isdigit():
        return norm_ts(int(s))
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y/%m/%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:19], fmt).timestamp()
        except Exception:
            pass
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        y, mo, d, h, mi, se = m.groups()
        try:
            return datetime(int(y), int(mo), int(d), int(h), int(mi), int(se or 0)).timestamp()
        except Exception:
            return None
    return None


def norm_self(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in TRUE_SET:
        return True
    if s in FALSE_SET:
        return False
    return None


def extract_list(raw):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for k in ("messages", "data", "items", "records", "list", "chat", "msgs", "msgList"):
            if k in raw and isinstance(raw[k], list):
                return raw[k]
        best = None
        for k, v in raw.items():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                if best is None or len(v) > len(raw[best]):
                    best = k
        if best:
            return raw[best]
    return None


def load_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".json", ".jsonl", ".ndjson"):
        if ext == ".json":
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        with open(path, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=delim))
    if ext in (".txt", ".log"):
        rows = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = re.split(r"\s*[|\t]\s*", line, maxsplit=2)
                if len(parts) >= 3:
                    rows.append({"ts": parts[0], "sender": parts[1], "content": parts[2]})
        return rows
    raise SystemExit("不支持的文件类型: %s（支持 json / jsonl / csv / tsv / txt）" % ext)


def normalize(raw):
    lst = extract_list(raw)
    if lst is None:
        raise SystemExit("无法识别文件结构：顶层既不是列表，也找不到 messages/data/items 等列表字段")
    out = []
    bad_ts = bad_self = empty = 0
    for m in lst:
        if not isinstance(m, dict):
            continue
        ts = norm_ts(dig(m, KEY_TS))
        slf = norm_self(dig(m, KEY_SELF))
        sender = dig(m, KEY_SENDER)
        content = dig(m, KEY_TEXT, "")
        mtype = str(dig(m, KEY_TYPE, "") or "")
        voice_text = dig(m, KEY_VOICE, "")
        if ts is None:
            bad_ts += 1
            continue
        if slf is None:
            bad_self += 1
            continue
        content = "" if content is None else str(content)
        voice_text = "" if voice_text is None else str(voice_text)
        if not content.strip() and not voice_text.strip():
            if mtype == "34" or "[语音" in content:
                content = "[语音]"
            elif mtype == "3":
                content = "[图片]"
            elif mtype == "47":
                content = "[表情]"
            else:
                empty += 1
                continue
        dt = datetime.fromtimestamp(ts)
        item = {
            "ts": round(float(ts), 3),
            "day": dt.strftime("%Y-%m-%d"),
            "hm": dt.strftime("%H:%M"),
            "sender": str(sender) if sender is not None else ("我" if slf else "TA"),
            "is_self": bool(slf),
            "content": content.replace("\r", " ").replace("\n", " ").strip(),
            "msg_type": mtype,
        }
        for k, vals in (("voice_text", KEY_VOICE), ("server_id", KEY_SVR)):
            v = dig(m, vals)
            if v not in (None, ""):
                item[k] = str(v)
        out.append(item)
    out.sort(key=lambda x: (x["ts"], x["sender"]))
    return out, {"raw": len(lst), "kept": len(out), "bad_ts": bad_ts,
                 "bad_self": bad_self, "empty": empty}


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def build_manifest(msgs, src, caliber="quick_text_only"):
    payload = json.dumps(msgs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    speakers = Counter(m["sender"] for m in msgs)
    voice = [m for m in msgs if m.get("voice_text")]
    days = sorted({m["day"] for m in msgs})
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": os.path.basename(src) if src else "-",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "count": len(msgs),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "active_days": len(days),
        "speakers": dict(speakers.most_common(10)),
        "voice_msgs": sum(1 for m in msgs if m["msg_type"] == "34" or "[语音" in m["content"]),
        "voice_transcribed": len(voice),
        "caliber": caliber,
        "privacy": "no_keys_no_raw_credentials",
    }


def to_txt(msgs, me=None, her=None, with_voice=False):
    self_counts = Counter(m["sender"] for m in msgs if m["is_self"])
    other_counts = Counter(m["sender"] for m in msgs if not m["is_self"])
    counts = Counter(m["sender"] for m in msgs)
    top = [k for k, _ in counts.most_common(2)]
    me_name = me or (self_counts.most_common(1)[0][0] if self_counts else (top[0] if top else "我"))
    her_name = her or (other_counts.most_common(1)[0][0] if other_counts else (top[1] if len(top) > 1 else "TA"))
    lines = []
    for m in msgs:
        text = m["content"]
        if with_voice and m.get("voice_text"):
            text = "[语音·已转写] " + m["voice_text"]
        if text.strip():
            lines.append("%s %s | %s | %s" % (m["day"], m["hm"], m["sender"], text))
    return "\n".join(lines) + "\n", me_name, her_name


def do_ingest(src, out_dir, with_voice=False, caliber="quick_text_only"):
    raw = load_any(src)
    msgs, st = normalize(raw)
    if not msgs:
        raise SystemExit("归一化后没有可用消息，请检查输入文件的字段与内容")
    os.makedirs(out_dir, exist_ok=True)
    std_path = os.path.join(out_dir, "standard_messages.json")
    txt_path = os.path.join(out_dir, "standard.txt")
    man_path = os.path.join(out_dir, "manifest.json")
    write_json(std_path, msgs)
    txt, me, her = to_txt(msgs, with_voice=with_voice)
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(txt)
    man = build_manifest(msgs, src, caliber)
    man["normalize_stats"] = st
    man["me"] = me
    man["her"] = her
    write_json(man_path, man)
    return msgs, man, txt_path, me, her


# ---------------------------------------------------------------------------
# doctor：环境自检，全部相对探测，绝不打印密钥内容
# ---------------------------------------------------------------------------
def has_module(name):
    return importlib.util.find_spec(name) is not None


def cmd_doctor(args):
    checks = []
    checks.append(("python", sys.version_info >= (3, 9), "Python %d.%d" % sys.version_info[:2],
                   "需要 Python 3.9+"))
    checks.append(("engine", os.path.isfile(ENGINE), "10 章纯标准库分析引擎",
                   "缺少 engine/analyze.py"))
    checks.append(("quick", True, "零第三方依赖，可直接运行", "-"))

    silk = None
    for base in (os.environ.get("CHATKIT_SILK_DIR", ""), os.path.join(ROOT, "engine", "silk")):
        if base and os.path.isfile(os.path.join(base, "silk_decoder.exe")):
            silk = os.path.join(base, "silk_decoder.exe")
            break
    voice_ok = has_module("funasr") and has_module("soxr") and has_module("torch") and bool(silk)
    checks.append(("voice_asr", voice_ok,
                   "FunASR + soxr + torch + silk_decoder（新音频转写）",
                   "仅当需要从 silk 音频新转文字时才需要；已有 voice_text 的数据无需此项"))

    ollama_ok = False
    try:
        host = os.environ.get("CHATKIT_OLLAMA_HOST", "http://127.0.0.1:11434")
        with urllib.request.urlopen(host + "/api/tags", timeout=2) as r:
            ollama_ok = r.status == 200
    except Exception:
        pass
    deep_ok = ollama_ok and has_module("numpy")
    checks.append(("deep_llm", deep_ok,
                   "Ollama 7B + numpy/bge（语义判定与向量检索）",
                   "设置 CHATKIT_OLLAMA_HOST 并安装 numpy / sentence-transformers"))

    report = {"root": ROOT, "python": sys.version.split()[0], "checks": []}
    for name, ok, desc, hint in checks:
        status = "OK" if ok else ("OPTIONAL" if name in ("voice_asr", "deep_llm") else "MISSING")
        report["checks"].append({"name": name, "status": status, "desc": desc, "hint": hint})
        print("[%-8s] %-12s %s" % (status, name, desc))
        if not ok and hint != "-":
            print("           -> %s" % hint)
    if args.json:
        write_json(os.path.join(args.out, "doctor.json"), report)
    return 0 if os.path.isfile(ENGINE) else 1


# ---------------------------------------------------------------------------
# run：三档 Profile
# ---------------------------------------------------------------------------
def mini_report(msgs, out_html, me, her):
    """小样本（<50 条）兜底报告：纯标准库，避免引擎的最小样本门槛阻断试跑。"""
    pos = ['喜欢', '爱你', '想你', '开心', '谢谢', '辛苦', '好', '棒', '顺利']
    neg = ['生气', '失望', '委屈', '难过', '烦', '累', '不舒服', '头疼']
    days = defaultdict(list)
    for m in msgs:
        days[m["day"]].append(m)
    rows = []
    for d in sorted(days):
        xs = days[d]
        p = sum(1 for x in xs if any(w in x["content"] for w in pos))
        n = sum(1 for x in xs if any(w in x["content"] for w in neg))
        rows.append("<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td></tr>" % (d, len(xs), p, n))
    t = sum(1 for m in msgs if m["is_self"])
    html = ("<html lang='zh'><meta charset='utf-8'><title>chatkit 精简报告</title>"
            "<style>body{font-family:sans-serif;max-width:860px;margin:32px auto;line-height:1.7}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:6px 10px}"
            "</style><h1>chatkit 精简分析报告</h1>"
            "<p>样本不足 50 条，已使用内置精简口径（非 10 章主口径）。共 %d 条，%s ~ %s，%s %d 条 / %s %d 条，语音转写 %d 条。</p>"
            "<h2>按日统计</h2><table><tr><th>日期</th><th>消息</th><th>正向词命中</th><th>负向词命中</th></tr>%s</table>"
            "</html>") % (len(msgs), msgs[0]["day"], msgs[-1]["day"], me, t, her, len(msgs) - t,
                          sum(1 for m in msgs if m.get("voice_text")), "".join(rows))
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(html)
    return "builtin_mini"


def run_engine(txt_path, out_html, me, her, anonymize=False, msg_count=999999, msgs=None):
    if msg_count < 50:
        return mini_report(msgs or [], out_html, me, her)
    cmd = [sys.executable, ENGINE, os.path.abspath(txt_path), os.path.abspath(out_html),
           "--me", me, "--her", her]
    if anonymize:
        cmd.append("--anonymize")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        raise SystemExit("分析引擎执行失败（退出码 %d）" % r.returncode)
    return "engine_10ch"


def ollama_ready():
    if os.environ.get("CHATKIT_OFFLINE") == "1":
        return False
    host = os.environ.get("CHATKIT_OLLAMA_HOST", "http://127.0.0.1:11434")
    want = os.environ.get("CHATKIT_OLLAMA_MODEL", "qwen2.5:7b").split(":")[0]
    try:
        with urllib.request.urlopen(host.rstrip("/") + "/api/tags", timeout=2) as r:
            obj = json.loads(r.read().decode("utf-8"))
        return any(str(m.get("name", "")).split(":")[0] == want
                   for m in obj.get("models", []))
    except Exception:
        return False


def _deep_help(out_dir):
    steps = [
        "# deep 档执行步骤（含语音 + 7B 语义 + 向量索引）",
        "",
        "前置：`python chatkit.py doctor` 确认 voice_asr 与 deep_llm 为 OK。",
        "",
        "1. 新音频转写（仅当需要转写 silk 原始音频时）：",
        "   python chatkit.py asr --audio-dir <silk 目录> --out <工作目录>/transcripts.jsonl \\",
        "       --merge-in <工作目录>/standard_messages.json --merge-out <工作目录>/with_asr.json",
        "2. 回灌转写：把 voice_text 写入标准消息的 content，再用 --profile voice 重跑主报告。",
        "3. 7B 语义定性：",
        "   python chatkit.py semantic --in <标准消息.json> --out <工作目录>/semantic --task conflict",
        "4. 向量/全文索引与混合检索：",
        "   python chatkit.py index build --in <标准消息.json> --out <工作目录>/index",
        "   python chatkit.py index search --index-dir <工作目录>/index --q \"排便\" --ctx 5",
        "",
        "口径红线：纯代码 / 7B 语义 / 含语音三套结果分别落盘，不混算、不互相覆盖。",
        "隐私红线：密钥、真实聊天记录、生产报告绝不提交到公开仓库。",
    ]
    p = os.path.join(out_dir, "deep_steps.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(steps) + "\n")
    return p


def _execute_deep(msgs, out_dir, args):
    """参数化执行 deep 子链路；缺依赖时自动降级，绝不阻断。"""
    import importlib.util
    def _load(name, file):
        spec = importlib.util.spec_from_file_location(name, os.path.join(DEEP, file))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    mod_idx = _load("ck_deep_index", "index.py")
    mod_sem = _load("ck_deep_semantic", "semantic.py")
    idx_dir = os.path.join(out_dir, "index")
    sem_dir = os.path.join(out_dir, "semantic")
    idx_meta = mod_idx.build(msgs, idx_dir, with_vector=True,
                             model_name=os.environ.get("CHATKIT_EMBED_MODEL", "BAAI/bge-small-zh-v1.5"))
    llm_ok = ollama_ready()
    sem_res = mod_sem.run("conflict", msgs, sem_dir,
                          os.environ.get("CHATKIT_OLLAMA_HOST", "http://127.0.0.1:11434"),
                          os.environ.get("CHATKIT_OLLAMA_MODEL", "qwen2.5:7b"),
                          dry_run=not llm_ok, max_items=getattr(args, "deep_max_items", 200))
    return {
        "index": idx_meta,
        "semantic": sem_res,
        "degraded": {
            "vector": idx_meta.get("vector") != "enabled",
            "llm": not llm_ok,
        },
        "steps": _deep_help(out_dir),
    }


def cmd_run(args):
    if not args.inp:
        raise SystemExit("请提供 --in <聊天记录文件>")
    if not os.path.isfile(args.inp):
        raise SystemExit("找不到输入文件: %s" % args.inp)
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    with_voice = args.profile in ("voice", "deep")
    caliber = {"quick": "quick_text_only",
               "voice": "voice_transcribed_code_only",
               "deep": "deep_llm_vector"}[args.profile]
    msgs, man, txt_path, me, her = do_ingest(args.inp, out_dir, with_voice, caliber)
    me = args.me or me
    her = args.her or her
    print("导入完成: %d 条 | %s ~ %s | 语音转写 %d 条 | 口径 %s" %
          (len(msgs), man["first_day"], man["last_day"], man["voice_transcribed"], caliber))

    if args.profile == "deep" and not args.execute:
        p = _deep_help(out_dir)
        print("deep 档已写出执行步骤: %s" % p)
        print("加 --execute 可参数化执行索引 + 7B 语义子链路（缺依赖自动降级）。")
        info = {"profile": "deep", "caliber": caliber, "steps": p,
                "manifest": os.path.join(out_dir, "manifest.json")}
        write_json(os.path.join(out_dir, "run_result.json"), info)
        if args.json:
            print(json.dumps(info, ensure_ascii=False))
        return 0

    if with_voice and man["voice_transcribed"] == 0:
        print("注意：数据中没有 voice_text 字段，voice 档将按纯文本执行。")
        print("如需新转写语音，请先完成 doctor 中的 voice_asr 依赖并生成 voice_text。")

    html = os.path.join(out_dir, "report_%s.html" % args.profile)
    engine_used = run_engine(txt_path, html, me, her, args.anonymize, len(msgs), msgs)
    info = {"profile": args.profile, "caliber": caliber, "report": html,
            "manifest": os.path.join(out_dir, "manifest.json"), "engine": engine_used}
    if args.profile == "deep" and args.execute:
        info["deep"] = _execute_deep(msgs, out_dir, args)
        man["deep"] = {"index_vector": info["deep"]["index"].get("vector"),
                       "semantic_dry_run": info["deep"]["degraded"]["llm"]}
        write_json(os.path.join(out_dir, "manifest.json"), man)
    write_json(os.path.join(out_dir, "run_result.json"), info)
    print("报告已生成: %s" % html)
    if args.json:
        print(json.dumps(info, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# search / export：词面 + 字符 bigram 近似语义，纯标准库
# ---------------------------------------------------------------------------
def bigrams(s):
    s = re.sub(r"\s+", "", str(s))
    return [s[i:i + 2] for i in range(len(s) - 1)] or [s]


def retrieve(msgs, q, mode="fts", limit=20, ctx="0", max_scan=200000):
    terms = [t for t in re.split(r"\s+", q.strip()) if t]
    if mode == "fts":
        hits = []
        for i, m in enumerate(msgs):
            txt = m["content"] + " " + m.get("voice_text", "")
            if all(t in txt for t in terms):
                hits.append((i, 1.0))
                if len(hits) >= limit:
                    break
        ranked = hits
    else:
        qb = Counter(bigrams(q))
        if not qb:
            ranked = []
        else:
            scores = []
            for i, m in enumerate(msgs[:max_scan]):
                mb = Counter(bigrams(m["content"] + " " + m.get("voice_text", "")))
                if not mb:
                    continue
                common = sum((qb & mb).values())
                score = common / math.sqrt(sum(qb.values()) * sum(mb.values()))
                if score > 0:
                    scores.append((i, score))
            scores.sort(key=lambda x: -x[1])
            ranked = scores[:limit]

    out = []
    for idx, sc in ranked:
        if ctx == "day":
            day = msgs[idx]["day"]
            lo = next((j for j in range(idx, -1, -1) if msgs[j]["day"] != day), 0)
            hi = next((j for j in range(idx + 1, len(msgs)) if msgs[j]["day"] != day), len(msgs))
            context = msgs[lo:hi]
        else:
            n = int(ctx) if str(ctx).isdigit() else 0
            context = msgs[max(0, idx - n):min(len(msgs), idx + n + 1)]
        out.append({"rank": len(out) + 1, "id": idx, "score": round(sc, 4),
                    "hit": msgs[idx], "context": context})
    return out


def load_standard(out_dir):
    p = os.path.join(out_dir, "standard_messages.json")
    if not os.path.isfile(p):
        raise SystemExit("找不到标准数据 %s，请先运行 ingest 或 run" % p)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def cmd_search(args):
    msgs = load_standard(args.out)
    res = retrieve(msgs, args.q, args.mode, args.limit, args.ctx, args.max_scan)
    print("命中 %d 条（共 %d 条消息，模式 %s，上下文 %s）" %
          (len(res), len(msgs), args.mode, args.ctx))
    for r in res:
        h = r["hit"]
        print("[%d] %s %s %s | %s (上下文 %d 条)" %
              (r["rank"], h["day"], h["hm"], h["sender"], h["content"][:120], len(r["context"])))
    if args.json:
        write_json(os.path.join(args.out, "search_result.json"), res)
    return 0


def cmd_export(args):
    msgs = load_standard(args.out)
    res = retrieve(msgs, args.q, args.mode, args.limit, args.ctx, args.max_scan)
    seen = {}
    for r in res:
        for m in r["context"]:
            key = (m["ts"], m["sender"], m["content"])
            tag = "命中" if m is r["hit"] else "上下文"
            if key not in seen or tag == "命中":
                seen[key] = (m, tag)
    lines = ["日期\t时间\t说话人\t标记\t内容"]
    for m, tag in sorted(seen.values(), key=lambda x: x[0]["ts"]):
        content = (m.get("voice_text") or m["content"]).replace("\t", " ").replace("\n", " ")
        lines.append("%s\t%s\t%s\t%s\t%s" % (m["day"], m["hm"], m["sender"], tag, content))
    text = "\n".join(lines) + "\n"
    if args.file:
        with open(args.file, "w", encoding="utf-8") as f:
            f.write(text)
        print("已导出 %d 行 -> %s" % (len(lines) - 1, args.file))
    else:
        sys.stdout.write(text)
    return 0


def _run_deep(module, rest):
    import importlib.util
    spec = importlib.util.spec_from_file_location("ck_deep_" + module,
                                                  os.path.join(DEEP, module + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.main(rest)


def main():
    # deep 子模块参数原样透传，避免顶层 argparse 与子模块 --in/--out 冲突
    argv = sys.argv[1:]
    if argv and argv[0] in ("asr", "index", "semantic"):
        return _run_deep(argv[0], argv[1:]) or 0
    ap = argparse.ArgumentParser(description="chatkit 聊天记录可复刻单入口")
    ap.add_argument("--out", default=os.environ.get("CHATKIT_OUT", DEFAULT_OUT),
                    help="输出目录（默认 <技能包>/out）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_out(parser):
        parser.add_argument("--out", default=None, help="输出目录（默认 <技能包>/out）")

    p = sub.add_parser("doctor", help="环境自检")
    add_out(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("ingest", help="导入并归一化任意格式聊天记录")
    add_out(p)
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--json", action="store_true")
    def _ingest(a):
        _, man, _, _, _ = do_ingest(a.inp, a.out)
        if a.json:
            print(json.dumps(man, ensure_ascii=False))
        else:
            print("已写出 standard_messages.json / standard.txt / manifest.json")
    p.set_defaults(fn=_ingest)

    p = sub.add_parser("run", help="一键分析与出报告")
    add_out(p)
    p.add_argument("--profile", choices=["quick", "voice", "deep"], default="quick")
    p.add_argument("--in", dest="inp")
    p.add_argument("--me")
    p.add_argument("--her")
    p.add_argument("--anonymize", action="store_true", help="真名替换为「我 / TA」")
    p.add_argument("--execute", action="store_true", help="deep 档参数化执行索引与语义子链路")
    p.add_argument("--deep-max-items", type=int, default=200)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_run)

    def add_deep(name, module, help_text):
        q = sub.add_parser(name, help=help_text)
        q.add_argument("rest", nargs="*", help="透传给 %s 子模块的参数" % module)
        q.set_defaults(fn=lambda a, m=module: _run_deep(m, a.rest))

    add_deep("asr", "asr", "参数化 silk 语音转写与 voice_text 回灌")
    add_deep("index", "index", "参数化 FTS5/向量索引构建与混合检索")
    add_deep("semantic", "semantic", "参数化本地 7B 语义定性（枚举+编号回填）")

    p = sub.add_parser("search", help="检索消息")
    add_out(p)
    p.add_argument("--q", required=True)
    p.add_argument("--mode", choices=["fts", "semantic"], default="fts")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--ctx", default="0", help="0 / 5 / 10 / 50 / day")
    p.add_argument("--max-scan", type=int, default=200000)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("export", help="导出制表符文本，便于粘贴 Excel 做专题统计")
    add_out(p)
    p.add_argument("--q", required=True)
    p.add_argument("--mode", choices=["fts", "semantic"], default="fts")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--ctx", default="0", help="0 / 5 / 10 / 50 / day")
    p.add_argument("--max-scan", type=int, default=200000)
    p.add_argument("--file", help="写入文件；不填则输出到标准输出")
    p.set_defaults(fn=cmd_export)

    args = ap.parse_args()
    if getattr(args, "out", None) is None:
        args.out = os.environ.get("CHATKIT_OUT", DEFAULT_OUT)
    os.makedirs(args.out, exist_ok=True)
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
