# LLM 标注与基线 · 冻结记录（论文附录用）

> **用途**：满足"标注指南与 LLM 版本/prompt 冻结留档"的硬性要求；任何人可据此复现。
> **冻结日期**：2026-10-14（本记录生成时）

## 1. 语料标注（P1）所用的 LLM 与参数

| 项 | 值 | 来源 |
|---|---|---|
| 请求模型名 | `deepseek-chat` | `p1_label_corpus.py:25` |
| **实际返回模型名** | **deepseek-flash** | 本次 B4 调用返回（API 侧的当前映射） |
| temperature | **0** | `p1_label_corpus.py:48` |
| 输出格式 | 仅 JSON：`{"sound_complaint": 0|1, "types": [...], "vague_reason": "..."}` | 同上 |
| types 取值域 | 连接/配对、续航/充电、做工/耐用、佩戴/舒适、麦克风/通话、功能/操作、物流/包装、价格/性价比、客服/售后、描述不符/假货、音质(听感)、非负面/无抱怨、其他 | `p1_label_corpus.py:26-28` |
| vague_reason 取值域 | NONE、sound_vague、anc_only、functional_not_sound、weak_praise、not_headphone、insufficient | 同上 |

**system prompt 原文（逐字，冻结）**：

```
You are a strict annotator for a headphone-seller analytics tool. Read the review and answer JSON
only: {"sound_complaint": 0|1, "types": ["..."], "vague_reason": "..."}. sound_complaint=1 only if
the review complains about SOUND/listening experience (bass/clarity/noise/volume/treble/distortion,
or ANC/leakage affecting listening); otherwise 0. types: 0+ items from [TYPES] (use 非负面/无抱怨 for
neutral or positive reviews; 音质(听感) when sound is the complaint). vague_reason: exactly one of
[VAGUE] — use anc_only when the only sound-related content is noise-cancelling, sound_vague when sound
is mentioned without a concrete symptom, functional_not_sound for non-sound faults, weak_praise for
mild praise, not_headphone when the product is not a headphone/earbud, insufficient when there is too
little information, NONE otherwise.
```

（`[TYPES]`／`[VAGUE]` 为上文取值域的 JSON 数组，实际拼接方式见 `p1_label_corpus.py:31-41`。）

## 2. B4 基线（本文新跑，冻结划分）

| 项 | 值 |
|---|---|
| 设置 | 零样本 / 5 示例（示例取自 train 划分，种子 42，3 正 2 负） |
| 批量 / 并发 | 30 条/次 ／ 4 路 |
| 调用成功 / 失败 | 86 / 0 |
| **token 消耗** | prompt **386,829** ＋ completion **40,609** ≈ **427,438** |
| 解析失败 | 0（本次） |

**⚠️ 循环性声明（必须写入论文）**：B4 的评测标签（`sound_negative_llm`）由**同一个 LLM**（P1 管线）
参与制作，故 LLM 在此评测上**天然占优**；即便如此，其 F1 仍**低于**本文方法（见下节）。
另：公开语料可能存在于预训练语料中，零样本结果中的**记忆成分无法排除**。

---

