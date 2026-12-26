# 口径分轨与隐私红线

## 三档口径（禁止混算）

| 口径 | 命令 | 说明 |
|---|---|---|
| 纯代码 · 不含语音 | `run --profile quick` | 只用文字消息；确定性词典与统计，不调用大模型 |
| 纯代码 · 含语音转写 | `run --profile voice` | 把 `voice_text` 回灌进正文后做同样的确定性分析；语音转写模型（如 FunASR）只做「声音→文字」，不做语义判断 |
| AI 语义 + 向量 | `run --profile deep` | 7B 只输出枚举与编号，代码回填原文逐字校验；向量与 FTS5 混合检索；结果写入独立平行索引 |

每档结果写入不同 `--out` 目录，并在 `manifest.json` 中写入 `caliber` 标签。对比结论时必须注明口径，不得把含语音与不含语音的指标混在一张表里当作同一口径。

## 隐私红线

以下资产**绝不**进入本技能包的公开分发、示例或提交记录：

- 数据库密钥文件、内存提取脚本产出、账号 wxid / 目录名
- 真实聊天记录原文（`standard_messages.json`、`standard.txt`、`out/` 下一切产物）
- 基于真实数据生成的 PDF / HTML 报告、向量索引、判定 JSON
- 任何可用于定位真实个人的昵称、地点、时间组合

公开演示一律使用 `sample/sample_messages.json`（完全虚构）或另行生成的模拟数据。

## 可移植性约定

- 不出现盘符绝对路径（如 `<盘符>\...`）、固定 Python 路径、固定账号目录
- 环境探测只通过 `doctor` 与环境变量（`CHATKIT_OUT`、`CHATKIT_PYTHON`、`CHATKIT_OLLAMA_HOST`、`CHATKIT_SILK_DIR`）
- 换机器、换数据只改 `--in` 与 `--out`，不改任何脚本
