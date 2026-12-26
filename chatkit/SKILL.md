---
name: chatkit
description: >-
  Import, normalize, analyze, search and export chat history locally with one
  zero-dependency CLI. Use when the user provides chat exports (JSON/JSONL/CSV/
  TXT) or asks for relationship/communication analysis, topic statistics, or
  context export from chat logs. Fully offline; no credentials or raw data leave
  the machine.
version: "1.1"
---

# chatkit · 聊天记录可复刻分析技能

任何 AI 工具读到本文件后，只需按下面的决策表执行命令即可，**不要去逐个阅读底层脚本**。

## 0. 铁律（先看）

1. **路径相对化**：所有路径相对本目录或 `--out`；不要写死盘符、账号目录、wxid 或 Python 解释器绝对路径。用 `sys.executable` 或 `python`。
2. **隐私红线**：绝不读取、输出、提交数据库密钥、真实聊天记录原文、生产报告或账号标识到公开仓库或网络。演示一律用 `sample/sample_messages.json`。
3. **口径红线**：`quick`（纯代码不含语音）、`voice`（含语音转写）、`deep`（7B 语义 + 向量）三档结果分开落盘，**不混算、不互相覆盖**。
4. **零依赖优先**：`quick` 与 `voice` 档只用 Python 标准库，不联网、不装包；`deep` 档才需要本地模型。

## 1. 快速开始（3 条命令）

```bash
python chatkit.py doctor
python chatkit.py run --profile quick --in sample/sample_messages.json --out out/demo
python chatkit.py export --q "排便" --ctx 5 --out out/demo
```

Windows 用户若不懂命令行：把聊天记录文件直接拖到 `一键分析.bat` 上即可自动出报告；详细步骤见 `新手三步上手.txt`，给 AI 的现成话术见 `给AI的口令.txt`。
`chatkit.bat` 为命令行双击入口（如 `chatkit.bat run --profile quick --in <文件>`）。

## 2. 意图 → 命令决策表

| 用户想做什么 | 执行 |
|---|---|
| 检查本机能不能跑 | `python chatkit.py doctor` |
| 只看导入结果 / 数据体检 | `python chatkit.py ingest --in <文件> --out <目录>` |
| 快速出统计与关系分析报告 | `python chatkit.py run --profile quick --in <文件> --out <目录>` |
| 数据已含语音转写文本，要纳入分析 | `python chatkit.py run --profile voice --in <文件> --out <目录>` |
| 要从原始 silk 音频新转文字 | `python chatkit.py asr --audio-dir <silk目录> --out <目录>/transcripts.jsonl --dry-run`，确认后去 `--dry-run` 并加 `--merge-in/--merge-out` 回灌 `voice_text`，再跑 `voice` |
| 7B 语义判定 / 向量检索一键执行 | `python chatkit.py run --profile deep --execute --in <文件> --out <目录>`（缺依赖自动降级，不阻断） |
| 建独立 FTS5/向量索引并混合检索 | `python chatkit.py index build --in <目录>/standard_messages.json --out <目录>/index`；`index search --index-dir <目录>/index --q "关键词" --ctx day --k all` |
| 7B 语义定性（枚举+编号回填） | `python chatkit.py semantic --in <目录>/standard_messages.json --out <目录>/semantic --task conflict`（先 `--dry-run` 生成切片） |
| 查某个词并看前后 N 条 | `python chatkit.py search --q "关键词" --ctx 5 --out <目录>` |
| 复制成 Excel 做专题统计（排便/生理期/羽毛球等） | `python chatkit.py export --q "关键词" --ctx 10 --out <目录> --file out/专题.tsv` |
| 语义近似检索（换词也能找到） | `python chatkit.py search --q "关键词" --mode semantic --out <目录>` |
| 通过 MCP 接入其他 AI 工具 | 见 `mcp/README.md`，5 个工具 `chatkit_doctor/ingest/run/search/export` |
| 交付前/CI 一键回归 | `python ci_check.py`（10 项，全用脱敏样例，离线） |

`--ctx` 支持 `0`（仅命中）、`5`、`10`、`50`、`day`（所在当天全部聊天记录）。`export` 输出制表符分隔的「日期 / 时间 / 说话人 / 标记[命中|上下文] / 内容」，按时间排序并自动去重。

## 3. 输入与输出契约

- **输入**：`.json`（顶层 list 或 `messages/data/items/records`）、`.jsonl`、`.csv`、`.tsv`、`.txt`（`时间 | 说话人 | 内容`）。字段别名自动识别，详见 `docs/data_schema.md`。
- **输出目录固定三件套**：
  - `standard_messages.json` — 统一标准消息（核心字段 `ts / day / hm / sender / is_self / content / msg_type`，可选 `voice_text / server_id`）
  - `standard.txt` — 供 10 章引擎使用的 `时间 | 说话人 | 内容` 文本
  - `manifest.json` — 条数、日期跨度、活跃天数、说话人分布、语音覆盖率、口径标签、SHA256 指纹
- **报告**：`report_quick.html` / `report_voice.html`（10 章深度报告），`run_result.json`（运行记录）。

## 4. 目录结构

```
chatkit/
├── SKILL.md              ← 你正在读：给 AI 的说明书
├── chatkit.py            ← 唯一入口（纯标准库）
├── chatkit.bat           ← Windows 双击入口
├── engine/               ← 10 章纯标准库分析引擎 + 模板 + 离线图表库
├── deep/                 ← 参数化 deep 链路：asr.py / index.py / semantic.py
├── mcp/                  ← MCP 薄封装（5 工具 + 路径沙箱 + 配置示例）
├── ci_check.py           ← 10 项离线回归自检
├── sample/               ← 脱敏模拟样例，供测试
├── docs/                 ← 数据契约、口径与隐私红线、deep 参数化说明
└── out/                  ← 运行时产物（已加入 .gitignore）
```

## 5. 常见情况处理

- **`bad_self` 丢了很多条**：输入缺少 `sender/is_self` 字段，补上后重跑 `ingest`。
- **报告里出现真实姓名**：加 `--anonymize`，或 `--me A --her B` 手动指定。
- **`doctor` 显示 `voice_asr` / `deep_llm` 为 OPTIONAL**：这是正常的，表示可选项未安装；`quick`/`voice` 档不受影响。
- **要换一套新聊天记录**：只需换 `--in` 与 `--out`，不要修改任何脚本。

## 6. 禁止事项

- 禁止把 `doctor` 探测到的密钥文件、真实消息、生产报告复制进本目录或上传。
- 禁止修改 `engine/analyze.py` 的词典与口径后与旧报告混算；新口径须另起 `--out` 目录。
- 禁止在 `SKILL.md` 或脚本中加入机器专属绝对路径。
