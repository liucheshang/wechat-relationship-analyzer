# -*- coding: utf-8 -*-
"""chatkit 一键自检（CI / 交付前验证，纯标准库，使用虚构样例，不触碰真实数据）。"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out", "ci_check")
SAMPLE = os.path.join(ROOT, "sample", "sample_messages.json")


def run(args, label):
    env = dict(os.environ, CHATKIT_OFFLINE="1")
    p = subprocess.run([sys.executable] + args, cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    ok = p.returncode == 0
    print("[%s] %s" % ("PASS" if ok else "FAIL", label))
    if not ok:
        print(p.stdout[-1500:])
        print(p.stderr[-1500:])
    return ok, p.stdout


def main():
    checks = [
        (["chatkit.py", "doctor"], "doctor"),
        (["chatkit.py", "run", "--profile", "quick", "--in", SAMPLE, "--out", OUT + "/quick", "--json"], "run quick"),
        (["chatkit.py", "run", "--profile", "voice", "--in", SAMPLE, "--out", OUT + "/voice", "--json"], "run voice"),
        (["chatkit.py", "run", "--profile", "deep", "--execute", "--in", SAMPLE, "--out", OUT + "/deep", "--json"], "run deep --execute"),
        (["chatkit.py", "search", "--q", "排便", "--ctx", "5", "--out", OUT + "/quick"], "search"),
        (["chatkit.py", "export", "--q", "排便", "--ctx", "5", "--out", OUT + "/quick", "--file", OUT + "/quick/export.tsv"], "export"),
        (["chatkit.py", "index", "search", "--index-dir", OUT + "/deep/index", "--q", "排便", "--ctx", "day"], "index search"),
        (["chatkit.py", "semantic", "--in", SAMPLE, "--out", OUT + "/semantic", "--task", "conflict", "--dry-run"], "semantic dry-run"),
        (["chatkit.py", "asr", "--audio-dir", os.path.join(ROOT, "sample"), "--out", OUT + "/asr.jsonl", "--dry-run"], "asr dry-run"),
        (["mcp/server.py", "--self-test"], "mcp self-test"),
    ]
    failed = []
    for args, label in checks:
        ok, _ = run(args, label)
        if not ok:
            failed.append(label)
    print("\n自检结果: %d/%d 通过" % (len(checks) - len(failed), len(checks)))
    if failed:
        print("失败项: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
