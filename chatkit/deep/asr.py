# -*- coding: utf-8 -*-
"""参数化本地语音转写（silk 解码 → soxr 16k 重采样 → FunASR，全程离线）。

用法：
  python chatkit.py asr --audio-dir <silk 目录> --out out/demo/transcripts.jsonl --dry-run
  python chatkit.py asr --audio-dir <silk 目录> --out out/demo/transcripts.jsonl \
      --transcripts <已有转写.jsonl> --merge-in out/voice/standard_messages.json \
      --merge-out out/voice_with_asr/standard_messages.json

说明：
- 文件名主干即 svr_id（如 123456.silk）；已有转写按 svr_id 幂等复用，不重复转写。
- 解码器路径可由 --silk-decoder 或环境变量 CHATKIT_SILK_DIR 指定；模型名由 --model 指定。
- 本脚本不接触微信数据库与密钥； decryption / 导出由外部工具完成，输入只认本地 .silk 文件。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
import wave

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_MODEL = "paraformer-zh"


def find_decoder(explicit=None):
    if explicit and os.path.isfile(explicit):
        return explicit
    base = os.environ.get("CHATKIT_SILK_DIR", "")
    if base:
        p = os.path.join(base, "silk_decoder.exe")
        if os.path.isfile(p):
            return p
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine", "silk", "silk_decoder.exe")
    return os.path.abspath(p) if os.path.isfile(p) else None


def load_reuse(path):
    out = {}
    if not path or not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("text") and r.get("svr_id") is not None:
                out[str(r["svr_id"])] = r
    return out


def merge_transcripts(msgs, recs, out_path):
    by_id = {str(r["svr_id"]): r for r in recs if r.get("text")}
    n = 0
    for m in msgs:
        sid = str(m.get("server_id") or "")
        r = by_id.get(sid)
        if not r:
            continue
        txt = str(r["text"]).strip()
        if not txt:
            continue
        m["voice_text"] = txt
        if m["content"].strip() in ("", "[语音]"):
            m["content"] = "[语音·已转写] " + txt
        n += 1
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(msgs, f, ensure_ascii=False, indent=1)
    return n


def run(a):
    t0 = time.time()
    files = sorted(glob.glob(os.path.join(a.audio_dir, "*.silk"))) if os.path.isdir(a.audio_dir) else []
    if a.limit:
        files = files[:a.limit]
    if not files and not a.dry_run:
        raise SystemExit("找不到 .silk 音频文件: %s" % a.audio_dir)
    reuse = load_reuse(a.transcripts)
    todo = [f for f in files if os.path.splitext(os.path.basename(f))[0] not in reuse]
    print("音频 %d 条 | 可复用 %d | 待新转 %d" % (len(files), len(reuse), len(todo)), flush=True)
    if a.dry_run:
        return {"audio": len(files), "reuse": len(reuse), "todo": len(todo),
                "decoder": find_decoder(a.silk_decoder), "dry_run": True}

    decoder = find_decoder(a.silk_decoder)
    if not decoder:
        raise SystemExit("找不到 silk_decoder.exe；请用 --silk-decoder 或 CHATKIT_SILK_DIR 指定其目录")
    try:
        import numpy as np
        import soxr
        from funasr import AutoModel
    except Exception as e:
        raise SystemExit("缺少 numpy / soxr / funasr；请先安装可选依赖（见 requirements.txt）。原始错误: %s" % e)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tmp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "_asr_tmp")
    os.makedirs(tmp, exist_ok=True)
    model = AutoModel(model=a.model, disable_update=True)
    print("FunASR 加载完成 %.0fs" % (time.time() - t0), flush=True)

    recs = []
    ok = empty = fail = 0
    with open(a.out, "w", encoding="utf-8") as fout:
        for r in reuse.values():
            r = dict(r)
            r["source"] = "reuse"
            fout.write(json.dumps(r, ensure_ascii=False) + "\n")
            recs.append(r)
        for i, path in enumerate(todo, 1):
            svr = os.path.splitext(os.path.basename(path))[0]
            pcm = os.path.join(tmp, "c.pcm")
            wav = os.path.join(tmp, "c.wav")
            try:
                subprocess.run([decoder, path, pcm, "-Fs_API", "24000"],
                               capture_output=True, timeout=60)
                raw = open(pcm, "rb").read()
                if len(raw) < 1000:
                    empty += 1
                    continue
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                a16 = soxr.resample(arr, 24000, 16000)
                with wave.open(wav, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                    w.writeframes((a16 * 32767).astype(np.int16).tobytes())
                res = model.generate(input=wav)
                text = (res[0]["text"] if res else "").strip()
                if not text:
                    empty += 1
                    continue
                rec = {"svr_id": svr, "text": text, "dur_s": round(len(a16) / 16000, 1),
                       "source": "new"}
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                recs.append(rec)
                ok += 1
            except Exception as e:
                fail += 1
                print("  #%d %s 失败: %s" % (i, svr, e), flush=True)
            if i % 50 == 0 or i == len(todo):
                fout.flush()
                print("  进度 %d/%d | 新成功 %d | 空 %d | 失败 %d | %.0fs" %
                      (i, len(todo), ok, empty, fail, time.time() - t0), flush=True)
    result = {"audio": len(files), "reuse": len(reuse), "new_ok": ok,
              "empty": empty, "fail": fail, "transcripts": a.out,
              "seconds": round(time.time() - t0, 1)}
    if a.merge_in:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        import chatkit as K
        msgs, _ = K.normalize(K.load_any(a.merge_in))
        merged = merge_transcripts(msgs, recs, a.merge_out or os.path.join(
            os.path.dirname(os.path.abspath(a.out)), "standard_messages_with_asr.json"))
        result["merged_voice_text"] = merged
        result["merged_out"] = a.merge_out or os.path.join(
            os.path.dirname(os.path.abspath(a.out)), "standard_messages_with_asr.json")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="chatkit 参数化 silk 语音转写")
    ap.add_argument("--audio-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--transcripts", help="已有转写 jsonl，按 svr_id 幂等复用")
    ap.add_argument("--silk-decoder", help="silk_decoder.exe 路径")
    ap.add_argument("--model", default=os.environ.get("CHATKIT_ASR_MODEL", DEFAULT_MODEL))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge-in", help="标准消息 JSON，把转写回灌为 voice_text")
    ap.add_argument("--merge-out", help="回灌后的标准消息输出路径")
    a = ap.parse_args(argv)
    print(json.dumps(run(a), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
