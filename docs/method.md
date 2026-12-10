# 方法说明

## 流程（五段，全部落盘）

研究问题拆解 → 检索式构造 → 题录/摘要筛 → 全文代理筛 → 四维质量评价 → 证据表 → 带 [S##] 的综述。

每一步的产物都在 `/app/output`，不靠过程记忆：`protocol.json`（检索式与纳排条款）、
`screening_round1.csv`、`screening_round2.csv`（两轮逐条决定与理由码）、`quality.csv`（量表得分）、
`evidence.csv`（方向 + 效应句 + 定位）、`prisma.json`（计数守恒）、`synthesis.md`（论断与证据编号）。

## 相关性打分

- 相关性 = 0.6 × 题名覆盖 + 0.4 × 摘要覆盖。
- 覆盖 = 命中实词数 / 问题实词数；英文去停用词，中文按二字窗口。
- 分档：题名 ≥ 0.34 或总分 ≥ 0.30 进纳入候选；0.12–0.30 转人工；其余按 E1 排除。

## 纳排条款与优先级

- 纳入 I1–I5：主题相关、对象匹配、方法或结果可提取、时间范围、语言范围。
- 排除 E1–E6：主题无关、对象不符、无可用结果、重复发表、全文不可得（只降级不排除）、非研究类型。
- 冲突处理：E4（去重）先于一切判定；E5（全文不可得）只降低证据等级，不直接排除；
  两条条款冲突时以更具体的条款为准，并把判定依据写进 `screening_round*.csv#reason`。

## 质量量表（四维，各 0–2 分）

- D1 设计明确性：摘要能否读出研究设计（RCT / 队列 / 病例对照 / 横断面 / 建模 / 评测）。
- D2 样本量：是否报告样本量或可比的规模指标。
- D3 对照与混杂：是否有对照、是否做调整。
- D4 报告完整性：是否报告结果与不确定度；仅题名可得记 0。
- 合计 ≥7 为 A、4–6 为 B、≤3 为 C。等级进入证据表，用于判定该条证据能不能支撑结论。

## 异常与降级路径

| 情况 | 处置 | 落点 |
|---|---|---|
| 候选为空 / 库不可用 | 不报错，记录状态，输出"材料不足"结论 | `protocol.json#databases`、`result.json#status` |
| 缺摘要 | 题名强命中则降级纳入并标 C；弱命中转人工，不静默排除 | `screening_round2.csv#reason_code` |
| 缺年份 / 单源记录 | 保留原值空缺，标 single_source，不做跨库一致性推断 | `prisma.json#single_source` |
| 术语歧义（同一概念多表述） | 同义词并入检索要素，逐条记录实际命中的词 | `protocol.json#search_strings` |
| 纳排条款冲突 | 按优先级裁定，理由写入 reason 字段 | `screening_round*.csv` |
| 证据互相矛盾 | 单列冲突段，标注"摘要层面无法裁定，需读全文" | `synthesis.md#4` |
| 计数不自洽 | `validation.json#failed` 直接失败，不交半成品 | `validation.json` |

## 复跑

```
python scripts/srv_flow.py all --case /input/case.json --work /app/work --out /app/output
```

运行期 `model_requests = 0`，全确定性代码，同一输入重复运行结果一致。
想改判某一条，改 `protocol.json` 的条款再重跑，不要手改 CSV。

单独跑对照用的基础做法：

```
python scripts/baseline_naive.py --case /input/case.json --out /app/output
```

## 限制

- 只读题录与摘要，不读全文；质量评价是摘要级筛查，不是正式 RoB。
- 不做语言外推、不做未发表研究推断；结论只覆盖案例材料范围。
- 相关性判定是词面覆盖，不是语义判断；语义相近但用词不同的记录会转人工而不是自动纳入。
