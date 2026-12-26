# 标准数据契约（schema_version 1.0）

## 核心字段

`standard_messages.json` 是按 `ts` 升序排列的对象数组。每条消息：

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `ts` | float | 是 | 秒级 Unix 时间戳，自动兼容毫秒/纳秒与常见日期字符串 |
| `day` | string | 是 | `YYYY-MM-DD`，本地时区 |
| `hm` | string | 是 | `HH:MM`，本地时区 |
| `sender` | string | 是 | 说话人名称；无法取得时用「我」/「TA」 |
| `is_self` | bool | 是 | 是否为我方发言 |
| `content` | string | 是 | 正文；无文字的消息保留 `[语音]` / `[图片]` / `[表情]` 占位 |
| `msg_type` | string | 否 | 原始类型码，如微信 `1` 文字、`34` 语音、`3` 图片 |
| `voice_text` | string | 否 | 语音转写文本；有此字段时 `--profile voice` 会回灌进分析 |
| `server_id` | string | 否 | 服务端消息 ID，用于跨数据集精确对齐 |

## 输入别名识别

- 时间：`ts / timestamp / time / createTime / create_time / msgTime / date / datetime / sendTime`
- 说话人：`is_self / isMe / self / sender / from_me / who / speaker / role / direction`
- 正文：`content / text / msg / message / strContent / body / msgText / pure_text`
- 类型：`msg_type / msgType / type / mtype / chat_type`
- 语音转写：`voice_text / transcript / asr_text / speech_text`

`is_self` 识别 `true/1/me/self/我/自己/发送` 与 `false/0/other/ta/她/他/对方/接收` 两组值。

## manifest.json

每次 `ingest` / `run` 自动生成，用于口径隔离与可复现校验：

```json
{
  "schema_version": "1.0",
  "source": "输入文件名",
  "sha256": "标准消息指纹",
  "count": 128742,
  "first_day": "2024-09-19",
  "last_day": "2026-12-24",
  "active_days": 827,
  "speakers": {"A": 80000, "B": 48742},
  "voice_msgs": 2575,
  "voice_transcribed": 2408,
  "caliber": "quick_text_only | voice_transcribed_code_only",
  "privacy": "no_keys_no_raw_credentials"
}
```

`caliber` 字段是口径红线：不同 caliber 的结果必须落在不同 `--out` 目录，禁止混算。
