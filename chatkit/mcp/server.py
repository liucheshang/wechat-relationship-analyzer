# -*- coding: utf-8 -*-
"""chatkit MCP 薄封装（stdio JSON-RPC 2.0，纯 Python 标准库）。

暴露 5 个工具，全部转发到 chatkit.py 子进程，不重写任何业务逻辑：
  chatkit_doctor / chatkit_ingest / chatkit_run / chatkit_search / chatkit_export

隐私沙箱：默认只允许读写 chatkit 包内的 out/ 与 sample/；可通过环境变量
CHATKIT_MCP_ROOT 追加一个允许的绝对工作目录（例如用户自己的数据目录）。
越界路径、绝对路径穿越、密钥类文件名一律拒绝。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "chatkit.py")
PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "chatkit"

TOOLS = [
    {"name": "chatkit_doctor",
     "description": "检查本机 chatkit 运行环境（Python/引擎/可选 ASR 与 7B 依赖），不读取任何聊天内容。",
     "inputSchema": {"type": "object", "properties": {
         "out": {"type": "string", "description": "可选：输出目录，用于保存 doctor.json"}},
         "additionalProperties": False}},
    {"name": "chatkit_ingest",
     "description": "导入并归一化聊天记录 JSON/JSONL/CSV/TSV/TXT，产出 standard_messages.json 与 manifest.json。",
     "inputSchema": {"type": "object", "properties": {
         "in": {"type": "string", "description": "输入文件路径（相对包目录或允许的工作目录）"},
         "out": {"type": "string", "description": "输出目录"},
         "json": {"type": "boolean", "description": "以 JSON 返回 manifest"}},
         "required": ["in"], "additionalProperties": False}},
    {"name": "chatkit_run",
     "description": "一键分析与生成 HTML 报告。profile: quick=纯代码不含语音，voice=含语音转写，deep=7B+向量（--execute 可参数化执行）。",
     "inputSchema": {"type": "object", "properties": {
         "in": {"type": "string", "description": "输入文件路径"},
         "out": {"type": "string", "description": "输出目录"},
         "profile": {"type": "string", "enum": ["quick", "voice", "deep"], "default": "quick"},
         "me": {"type": "string"}, "her": {"type": "string"},
         "anonymize": {"type": "boolean"},
         "execute": {"type": "boolean", "description": "deep 档是否参数化执行索引与语义子链路"},
         "json": {"type": "boolean"}},
         "required": ["in"], "additionalProperties": False}},
    {"name": "chatkit_search",
     "description": "按关键词检索消息，支持上下文前后 N 条或当天全部。",
     "inputSchema": {"type": "object", "properties": {
         "q": {"type": "string", "description": "检索词"},
         "out": {"type": "string", "description": "已 ingest/run 的输出目录"},
         "mode": {"type": "string", "enum": ["fts", "semantic"], "default": "fts"},
         "ctx": {"type": "string", "description": "0 / 5 / 10 / 50 / day", "default": "0"},
         "limit": {"type": "integer", "default": 20},
         "json": {"type": "boolean"}},
         "required": ["q", "out"], "additionalProperties": False}},
    {"name": "chatkit_export",
     "description": "导出制表符分隔的命中行+上下文行（日期/时间/说话人/标记/内容），便于粘贴 Excel 做专题统计。",
     "inputSchema": {"type": "object", "properties": {
         "q": {"type": "string"}, "out": {"type": "string"},
         "mode": {"type": "string", "enum": ["fts", "semantic"], "default": "fts"},
         "ctx": {"type": "string", "description": "0 / 5 / 10 / 50 / day", "default": "0"},
         "limit": {"type": "integer", "default": 500},
         "file": {"type": "string", "description": "可选：写入文件路径；不填则返回 TSV 文本"}},
         "required": ["q", "out"], "additionalProperties": False}},
]


def allowed_roots():
    roots = [os.path.join(ROOT, "out"), os.path.join(ROOT, "sample")]
    extra = os.environ.get("CHATKIT_MCP_ROOT", "")
    if extra and os.path.isdir(extra):
        roots.append(os.path.abspath(extra))
    return roots


def resolve_safe(value, must_exist=False):
    p = value if os.path.isabs(value) else os.path.join(ROOT, value)
    p = os.path.abspath(p)
    base = os.path.basename(p).lower()
    for bad in ("key", "secret", "password", "masterkey", "wxid_"):
        if bad in base:
            raise ValueError("拒绝访问疑似凭据/账号文件: %s" % base)
    if not any(p == r or p.startswith(r + os.sep) for r in allowed_roots()):
        raise ValueError("路径超出允许范围: %s（可在 CHATKIT_MCP_ROOT 中授权工作目录）" % p)
    if must_exist and not os.path.isfile(p):
        raise ValueError("文件不存在: %s" % p)
    return p


def to_cli(tool, args):
    cmd = [sys.executable, CLI]
    mapping = {"chatkit_doctor": "doctor", "chatkit_ingest": "ingest",
               "chatkit_run": "run", "chatkit_search": "search", "chatkit_export": "export"}
    cmd.append(mapping[tool])
    for k, v in args.items():
        if v is None or v is False:
            continue
        if k in ("in", "out", "file") and isinstance(v, str):
            v = resolve_safe(v, must_exist=(k == "in"))
        if k == "json" or k == "anonymize" or k == "execute":
            if v:
                cmd.append("--" + k)
            continue
        cmd.append("--" + k)
        if not isinstance(v, bool):
            cmd.append(str(v))
    return cmd


def call_tool(name, args):
    try:
        if name not in {t["name"] for t in TOOLS}:
            raise ValueError("未知工具: %s" % name)
        cmd = to_cli(name, args or {})
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        text = (p.stdout or "").strip()
        if p.stderr and p.stderr.strip():
            text += ("\n" + p.stderr.strip()) if text else p.stderr.strip()
        return {"content": [{"type": "text", "text": text or "(无输出)"}],
                "isError": p.returncode != 0}
    except Exception as e:
        return {"content": [{"type": "text", "text": "错误: %s" % e}], "isError": True}


def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL_VERSION,
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": SERVER_NAME, "version": "1.1"}}
    elif method in ("notifications/initialized", "notifications/cancelled"):
        return None
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        result = call_tool(msg.get("params", {}).get("name"),
                           msg.get("params", {}).get("arguments", {}))
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "Method not found: %s" % method}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def self_test():
    ok = True
    for name, args in [
        ("chatkit_doctor", {}),
        ("chatkit_run", {"in": "sample/sample_messages.json", "out": "out/mcp_test", "json": True}),
        ("chatkit_search", {"q": "周末", "out": "out/mcp_test", "ctx": "5"}),
        ("chatkit_export", {"q": "周末", "out": "out/mcp_test", "ctx": "5"}),
    ]:
        r = call_tool(name, args)
        print("[%s] %s" % ("PASS" if not r["isError"] else "FAIL", name))
        ok = ok and not r["isError"]
    blocked = call_tool("chatkit_ingest", {"in": "C:/Windows/win.ini", "out": "out/mcp_test"})
    safe = blocked["isError"] and "超出允许范围" in blocked["content"][0]["text"]
    print("[%s] path sandbox" % ("PASS" if safe else "FAIL"))
    return 0 if (ok and safe) else 1


def main():
    if "--self-test" in sys.argv:
        return self_test()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
