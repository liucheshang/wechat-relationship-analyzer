# chatkit MCP 接入

`mcp/server.py` 是对 `chatkit.py` 的薄封装：stdio 换行分隔 JSON-RPC 2.0，纯标准库，只暴露 5 个工具。

| 工具 | 对应命令 |
|---|---|
| `chatkit_doctor` | `doctor` |
| `chatkit_ingest` | `ingest` |
| `chatkit_run` | `run`（支持 `profile=quick/voice/deep`、`execute`） |
| `chatkit_search` | `search` |
| `chatkit_export` | `export` |

## 配置

把 `config.example.json` 里的 `<chatkit 绝对路径>` 换成实际路径，加入任意 MCP 客户端（Claude Desktop / Cursor / WorkBuddy 自定义连接器等）的 `mcpServers` 配置。

## 隐私沙箱

- 默认只允许读写 `chatkit/out/` 与 `chatkit/sample/`。
- 需要分析自己的数据目录时，设置 `CHATKIT_MCP_ROOT` 为该目录的绝对路径。
- 文件名含 `key / secret / password / masterkey / wxid_` 的路径一律拒绝。

## 自检

```bash
python mcp/server.py --self-test
```
