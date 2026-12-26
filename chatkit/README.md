# chatkit · 聊天记录一键分析技能包

把聊天记录「导入 → 归一化 → 分析 → 关键词检索 → 带上下文导出 Excel」收口成**一个命令**：本机离线、不上传一条消息、零第三方依赖，整包复制给任何人或任何 AI 都能直接复刻。

## 完全不懂命令行？拖进去就行

1. 先用任意可信导出工具把微信聊天记录导出成 `.txt / .csv / .json`（本包不负责解密和提取）。
2. **把文件直接拖到 `一键分析.bat` 图标上**松开鼠标（或双击 bat 后输入路径）。
3. 浏览器会自动打开 `report_quick.html` 深度报告。

详细图文步骤看 `新手三步上手.txt`；要让 WorkBuddy / 豆包帮你跑或解读，复制 `给AI的口令.txt` 里的现成话术。

## 5 分钟上手

```bash
# 1. 环境自检
python chatkit.py doctor

# 2. 用内置脱敏样例跑通全流程
python chatkit.py run --profile quick --in sample/sample_messages.json --out out/demo

# 3. 专题检索 + 导出到 Excel
python chatkit.py export --q "关键词" --ctx 5 --out out/demo --file out/demo/关键词.tsv
```

Windows 用户可直接双击 `chatkit.bat`；带参数示例：`chatkit.bat run --profile quick --in "<你的聊天记录.json>"`。

## 换用自己的数据

支持 `.json` / `.jsonl` / `.csv` / `.tsv` / `.txt`，无需改代码：

```bash
python chatkit.py run --profile quick --in "你的聊天记录.json" --out "输出目录"
```

- 想匿名化报告：加 `--anonymize`
- 想指定谁是我/TA：加 `--me 名字A --her 名字B`
- 数据已含语音转写 `voice_text` 字段：把 `--profile quick` 换成 `--profile voice`，转写文本会计入分析
- 需要 7B 语义与向量检索：先 `doctor` 确认 `deep_llm` 为 OK，再用 `run --profile deep` 看步骤清单

## 三档能力

| Profile | 内容 | 依赖 | 产物 |
|---|---|---|---|
| `quick` | 纯代码统计与关系分析，10 章 HTML 报告 | 无（仅标准库） | `report_quick.html` + `manifest.json` |
| `voice` | 纳入已有语音转写文本，同样零依赖 | 无（新转 silk 音频才需 FunASR） | `report_voice.html` |
| `deep` | 10 章报告 + 参数化 FTS5/向量索引 + 7B 语义层 | 可选 Ollama 7B + numpy/bge，缺依赖自动降级 | `report_deep.html` + `index/` + `semantic/` + `deep_steps.md` |

## 深度链路（阶段二 · 参数化脱敏版）

```bash
python chatkit.py run --profile deep --execute --in sample/sample_messages.json --out out/demo_deep
python chatkit.py index search --index-dir out/demo_deep/index --q "关键词" --ctx day --k all
python chatkit.py semantic --in out/demo_deep/standard_messages.json --out out/demo_deep/semantic --task conflict --dry-run
python chatkit.py asr --audio-dir <silk目录> --out out/demo_deep/transcripts.jsonl --dry-run
```

`deep/asr.py`、`deep/index.py`、`deep/semantic.py` 由原本地语音转写、平行向量索引、7B 语义判定链路参数化而来，去除了账号/wxid/盘符硬编码；详见 `docs/deep.md`。所有依赖惰性加载：`quick`/`voice` 档依旧零第三方依赖。

## 给 AI 工具用

- **Skill 方式**：把整个 `chatkit/` 目录交给任意 AI，让它先读 `SKILL.md` 即可。
- **MCP 方式**：`python mcp/server.py --self-test`，再把 `mcp/config.example.json` 加入 MCP 客户端；暴露 5 个工具并带路径沙箱，详见 `mcp/README.md`。
- **CI 自检**：`python ci_check.py`，10 项回归全部使用虚构样例、离线运行。

## 隐私与口径

- 本包不含任何真实聊天记录、密钥或账号标识；`sample/` 为完全虚构数据。
- `out/` 已加入 `.gitignore`，运行产物不会随包泄露。
- 纯代码 / 含语音 / 7B 语义三套口径分开存放，请勿混算。
