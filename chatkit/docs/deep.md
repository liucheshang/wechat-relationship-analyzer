# deep 档参数化链路说明

本目录把原先散落在完整本地链路里的三个重能力改造成**参数化、可移植、脱敏**的子模块，全部惰性加载，不绑定任何账号、盘符、wxid 或固定场次。

| 子模块 | 对应本地原链路 | 关键参数化点 | 重依赖 |
|---|---|---|---|
| `deep/asr.py` | `voice_batch_1224.py` / `voice_merge_1224.py` | `--audio-dir`、`--transcripts`（按 svr_id 幂等复用）、`--silk-decoder`、`--model`、`--merge-in/--merge-out` | funasr / soxr / torch / numpy / silk_decoder.exe |
| `deep/index.py` | `voice_index.py` / `vector_search.py` / `voice_search_app.py` | `--in`（标准消息）、`--out`（独立索引目录）、`--model`、`--no-vector`、`--k all`、`--ctx 0/5/10/50/day`、`--mode fts/vector/hybrid` | 可选 sentence-transformers / numpy |
| `deep/semantic.py` | `voice_llm.py` / `llm_local.py` | `--in`、`--out`、`--task conflict/irony`、`--host`、`--model`、`--max-items`、`--dry-run`、`--no-resume` | 仅需本地 Ollama HTTP（模块自身纯标准库） |

## 一键执行

```bash
python chatkit.py doctor
python chatkit.py run --profile deep --execute --in sample/sample_messages.json --out out/demo_deep
```

- 先按 `voice` 口径生成 10 章报告与 `manifest.json`；
- 再在 `<out>/index/` 建独立 FTS5（+ 可选 bge 向量）索引，在 `<out>/semantic/` 生成语义切片或判定；
- 缺 `numpy/sentence-transformers` 时自动降级为纯 FTS；Ollama 未就绪或 `CHATKIT_OFFLINE=1` 时自动生成切片而不调用模型，不阻断交付。

## 分步执行

```bash
# 1. silk 音频转写与回灌（仅新音频需要）
python chatkit.py asr --audio-dir <silk目录> --out <out>/transcripts.jsonl --dry-run
python chatkit.py asr --audio-dir <silk目录> --out <out>/transcripts.jsonl \
    --transcripts <已有.jsonl> --merge-in <out>/standard_messages.json --merge-out <out>/with_asr.json

# 2. 混合索引与检索
python chatkit.py index build --in <out>/standard_messages.json --out <out>/index
python chatkit.py index search --index-dir <out>/index --q "关键词" --ctx day --k all
python chatkit.py index export --index-dir <out>/index --q "关键词" --ctx 5 --file <out>/专题.tsv

# 3. 7B 语义定性（枚举 + Q 编号回填防幻觉）
python chatkit.py semantic --in <out>/standard_messages.json --out <out>/semantic --task conflict --dry-run
python chatkit.py semantic --in <out>/standard_messages.json --out <out>/semantic --task conflict
```

## 口径与隐私红线

1. 每个子模块写入**独立 `--out` 目录**，绝不覆盖任何历史索引或 verdicts。
2. `quick` / `voice` / `deep` 三套口径不得混算；`manifest.json` 记录 `caliber` 与 SHA256 指纹。
3. 语义层严格只输出封闭枚举与真实存在的 Q 编号，代码按 `manifest` 逐字回填校验，幻觉证据直接剔除。
4. 本包不含任何真实聊天记录、密钥、账号标识；演示一律使用 `sample/sample_messages.json`。
