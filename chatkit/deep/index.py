# -*- coding: utf-8 -*-
"""参数化 FTS5 + 向量混合索引（从标准消息构建，零硬编码路径）。

用法：
  python chatkit.py index build --in out/demo/standard_messages.json --out out/demo/index
  python chatkit.py index build --in ... --out ... --no-vector   # 纯 FTS，零第三方依赖
  python chatkit.py index search --index-dir out/demo/index --q "关键词" --ctx 5
  python chatkit.py index export --index-dir out/demo/index --q "关键词" --ctx 5 --file out/demo/专题.tsv

口径：独立输出目录，绝不覆盖任何历史索引。FTS 使用 unicode61 + 字符 bigram，
中文无需分词器；向量为可选增强（默认 BAAI/bge-small-zh-v1.5），混合检索用 RRF 融合。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_MODEL = "BAAI/bge-small-zh-v1.5"
DB_NAME = "chat_index.db"
VEC_NAME = "vec_index.npy"
IDS_NAME = "vec_ids.npy"
META_NAME = "vec_index_meta.json"


def bigrams(s):
    s = "".join(str(s or "").split())
    if len(s) < 2:
        return [s] if s else []
    return [s[i:i + 2] for i in range(len(s) - 1)]


def display_text(m):
    """正文：有语音转写时优先转写文本（可同时保留原文标记）。"""
    v = m.get("voice_text") or ""
    c = m.get("content") or ""
    if v and (not c or c.strip() in ("[语音]", "[语音] ")):
        return v
    return (c + " " + v).strip() if v else c


def load_messages(path):
    """支持标准消息 JSON / JSONL / 任意 chatkit.load_any 可识别格式。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    import chatkit as K
    raw = K.load_any(path)
    msgs, _ = K.normalize(raw)
    return msgs


def create_db(msgs, db_path):
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute("""create table messages(
        id integer primary key, ts real, day text, hm text, sender text,
        is_self integer, content text, msg_type text, voice_text text, is_text integer)""")
    rows = []
    for i, m in enumerate(msgs, 1):
        txt = display_text(m)
        is_text = 1 if txt.strip() else 0
        rows.append((i, m["ts"], m["day"], m["hm"], m["sender"],
                     1 if m["is_self"] else 0, m["content"], m.get("msg_type", ""),
                     m.get("voice_text", ""), is_text))
    c.executemany("insert into messages values(?,?,?,?,?,?,?,?,?,?)", rows)
    c.execute("create virtual table fts using fts5(bg, content='', tokenize='unicode61')")
    c.executemany("insert into fts(rowid, bg) values (?,?)",
                  [(r[0], " ".join(bigrams(r[6] + " " + (r[8] or ""))))
                   for r in rows if r[9]])
    conn.commit()
    conn.close()
    return len(rows), sum(1 for r in rows if r[9])


def load_model(name):
    try:
        from sentence_transformers import SentenceTransformer
    except Exception as e:
        raise RuntimeError("缺少 sentence-transformers（或 numpy），无法构建向量；加 --no-vector 可只建 FTS 索引。原始错误: %s" % e)
    return SentenceTransformer(name)


def build_vectors(msgs, out_dir, model_name, batch_size=128):
    import numpy as np
    m = load_model(model_name)
    dim = int(m.get_sentence_embedding_dimension())
    texts = [display_text(x) for x in msgs]
    vecs = []
    for i in range(0, len(texts), batch_size):
        emb = m.encode(texts[i:i + batch_size], batch_size=batch_size,
                       normalize_embeddings=True, show_progress_bar=False)
        vecs.append(np.asarray(emb, dtype=np.float32))
    E = np.vstack(vecs) if vecs else np.zeros((0, dim), dtype=np.float32)
    ids = list(range(1, len(msgs) + 1))
    with open(os.path.join(out_dir, VEC_NAME + ".tmp"), "wb") as f:
        np.save(f, E)
    with open(os.path.join(out_dir, IDS_NAME + ".tmp"), "wb") as f:
        np.save(f, np.array(ids, dtype=np.int64))
    os.replace(os.path.join(out_dir, VEC_NAME + ".tmp"), os.path.join(out_dir, VEC_NAME))
    os.replace(os.path.join(out_dir, IDS_NAME + ".tmp"), os.path.join(out_dir, IDS_NAME))
    return dim, E.shape[0]


def build(msgs, out_dir, with_vector=True, model_name=DEFAULT_MODEL, batch_size=128):
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    db_path = os.path.join(out_dir, DB_NAME)
    n_rows, n_text = create_db(msgs, db_path)
    meta = {
        "schema_version": "1.0", "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": n_rows, "text_rows": n_text, "db": DB_NAME,
        "fts": "fts5(unicode61 + bigrams)", "vector": "disabled",
        "model": None, "dim": None, "seconds": round(time.time() - t0, 2),
    }
    if with_vector:
        try:
            dim, n_vec = build_vectors(msgs, out_dir, model_name, batch_size)
            meta.update({"vector": "enabled", "model": model_name,
                         "dim": dim, "vec_count": n_vec,
                         "vec_file": VEC_NAME, "ids_file": IDS_NAME})
        except Exception as e:
            meta["vector"] = "unavailable"
            meta["vector_error"] = str(e)
            print("向量不可用，已降级为纯 FTS：%s" % e, flush=True)
    with open(os.path.join(out_dir, META_NAME), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


def read_db(index_dir):
    conn = sqlite3.connect(os.path.join(index_dir, DB_NAME))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("select * from messages order by id").fetchall()
    conn.close()
    msgs = []
    for r in rows:
        msgs.append({
            "ts": r["ts"], "day": r["day"], "hm": r["hm"], "sender": r["sender"],
            "is_self": bool(r["is_self"]), "content": r["content"],
            "msg_type": r["msg_type"], "voice_text": r["voice_text"] or "",
        })
    return msgs


def fts_rank(index_dir, q, topk=50):
    terms = [t for t in re.split(r"\s+", q.strip()) if t]
    if not terms:
        return []
    conn = sqlite3.connect(os.path.join(index_dir, DB_NAME))
    out = []
    for t in terms:
        bgs = " ".join(bigrams(t))
        if not bgs:
            continue
        try:
            rows = conn.execute(
                "select rowid, bm25(fts) as sc from fts where fts match ? order by sc limit ?",
                (bgs, topk * 2)).fetchall()
        except Exception:
            continue
        for rid, sc in rows:
            out.append((int(rid), -float(sc)))
    conn.close()
    best = {}
    for rid, sc in out:
        if rid not in best or sc > best[rid]:
            best[rid] = sc
    return sorted(best.items(), key=lambda x: -x[1])[:topk]


def vec_rank(index_dir, q, topk=50, model_name=DEFAULT_MODEL):
    import numpy as np
    ep = os.path.join(index_dir, VEC_NAME)
    ip = os.path.join(index_dir, IDS_NAME)
    if not (os.path.isfile(ep) and os.path.isfile(ip)):
        return []
    E = np.load(ep, mmap_mode="r")
    ids = np.load(ip)
    m = load_model(model_name)
    qv = np.asarray(m.encode([q], normalize_embeddings=True, show_progress_bar=False),
                    dtype=np.float32)[0]
    scores = np.asarray(E) @ qv
    order = np.argsort(-scores)[:topk]
    return [(int(ids[i]), float(scores[i])) for i in order]


def with_context(msgs, idx, ctx):
    if ctx == "day":
        day = msgs[idx]["day"]
        lo = next((j for j in range(idx, -1, -1) if msgs[j]["day"] != day), 0)
        hi = next((j for j in range(idx + 1, len(msgs)) if msgs[j]["day"] != day), len(msgs))
        return msgs[lo:hi]
    n = int(ctx) if str(ctx).isdigit() else 0
    return msgs[max(0, idx - n):min(len(msgs), idx + n + 1)]


def search(index_dir, q, k="all", ctx="0", mode="hybrid", model_name=DEFAULT_MODEL):
    msgs = read_db(index_dir)
    meta_path = os.path.join(index_dir, META_NAME)
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.isfile(meta_path) else {}
    use_vec = mode == "hybrid" and meta.get("vector") == "enabled"
    f = fts_rank(index_dir, q, 100)
    v = vec_rank(index_dir, q, 100, meta.get("model") or model_name) if use_vec else []
    rrf = {}
    for rank, (rid, _) in enumerate(f, 1):
        rrf[rid] = rrf.get(rid, 0.0) + 1.0 / (60 + rank)
    for rank, (rid, _) in enumerate(v, 1):
        rrf[rid] = rrf.get(rid, 0.0) + 1.0 / (60 + rank)
    if mode == "fts":
        ranked = f
    elif mode == "vector":
        ranked = v
    else:
        ranked = sorted(rrf.items(), key=lambda x: -x[1])
    limit = len(ranked) if str(k).lower() in ("all", "0", "") else min(int(k), len(ranked))
    out = []
    for rid, sc in ranked[:limit]:
        idx = rid - 1
        if 0 <= idx < len(msgs):
            out.append({"rank": len(out) + 1, "id": rid, "score": round(sc, 5),
                        "hit": msgs[idx], "context": with_context(msgs, idx, ctx)})
    return out


def export_tsv(results, path=None):
    seen = {}
    for r in results:
        for m in r["context"]:
            key = (m["ts"], m["sender"], m["content"])
            tag = "命中" if m is r["hit"] else "上下文"
            if key not in seen or tag == "命中":
                seen[key] = (m, tag)
    lines = ["日期\t时间\t说话人\t标记\t内容"]
    for m, tag in sorted(seen.values(), key=lambda x: x[0]["ts"]):
        content = display_text(m).replace("\t", " ").replace("\n", " ")
        lines.append("%s\t%s\t%s\t%s\t%s" % (m["day"], m["hm"], m["sender"], tag, content))
    text = "\n".join(lines) + "\n"
    if path:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return text, len(lines) - 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="chatkit 参数化 FTS5/向量混合索引")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build")
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--no-vector", action="store_true")
    p.add_argument("--batch-size", type=int, default=128)
    p.set_defaults(fn=lambda a: print(json.dumps(build(load_messages(a.inp), a.out,
                                                       not a.no_vector, a.model,
                                                       a.batch_size), ensure_ascii=False, indent=1)))
    p = sub.add_parser("search")
    p.add_argument("--index-dir", required=True)
    p.add_argument("--q", required=True)
    p.add_argument("--k", default="20")
    p.add_argument("--ctx", default="0")
    p.add_argument("--mode", choices=["fts", "vector", "hybrid"], default="hybrid")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--json", action="store_true")
    def _search(a):
        res = search(a.index_dir, a.q, a.k, a.ctx, a.mode, a.model)
        print("命中 %d 条（模式 %s，上下文 %s）" % (len(res), a.mode, a.ctx))
        for r in res[:50]:
            h = r["hit"]
            print("[%d] %s %s %s | %s (上下文 %d 条)" %
                  (r["rank"], h["day"], h["hm"], h["sender"],
                   display_text(h)[:120], len(r["context"])))
        if a.json:
            with open(os.path.join(a.index_dir, "search_result.json"), "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
    p.set_defaults(fn=_search)
    p = sub.add_parser("export")
    p.add_argument("--index-dir", required=True)
    p.add_argument("--q", required=True)
    p.add_argument("--k", default="all")
    p.add_argument("--ctx", default="0")
    p.add_argument("--mode", choices=["fts", "vector", "hybrid"], default="hybrid")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--file")
    def _export(a):
        res = search(a.index_dir, a.q, a.k, a.ctx, a.mode, a.model)
        text, n = export_tsv(res, a.file)
        if a.file:
            print("已导出 %d 行 -> %s" % (n, a.file))
        else:
            sys.stdout.write(text)
    p.set_defaults(fn=_export)
    args = ap.parse_args(argv)
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
