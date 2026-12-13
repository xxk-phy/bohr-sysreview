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

## 增量复查（delta）

题库更新一次就整批重跑，既慢又难解释"这次变了什么"。delta 模式的做法：

1. 对每条记录计算内容哈希：`sha1(题名 \x1f 摘要 \x1f 年份 \x1f DOI 归一化后)`；
2. 与上一轮案例的哈希表比对，得到 changed / added / removed 三类；
3. 只对 changed + added 重新走两轮筛选，其余从上一轮 `screening_round1/2.csv` 逐字复用；
4. 合并成 `decisions_final.csv`，每行标 `reused=recheck|reuse`；
5. 默认再跑一次全量做对拍，逐条比对决定写入 `delta_report.json#consistency`，不一致就判失败。

去重顺序和 sid 编号沿用全量规则，所以复用不会改变记录的 S 编号。

## 参考集回测

案例里有 `reference_set`（金标参考）时：

1. `collect()` 用对象 id 把参考集整块跳过，不进入候选池；若跳过后候选不足 3 条，判定“参考集本身就是候选池”，退回普通模式；
2. 筛完后按 DOI（归一化）优先、题名分词归一化兜底，把每篇参考对到候选记录；
3. 输出逐条状态 `included / manual / excluded / missing` 与理由码，算召回率；
4. 缺失的参考题名生成 `gap_queries` 补检索清单，写进 `reference_check.json` 与 `synthesis.md` 第 8 节。

这条路径的意义是：召回不足会被显式记录成“检索缺口 + 补检索动作”，而不是被纳入集掩盖。

## 限制

- 只读题录与摘要，不读全文；质量评价是摘要级筛查，不是正式 RoB。
- 不做语言外推、不做未发表研究推断；结论只覆盖案例材料范围。
- 相关性判定是词面覆盖，不是语义判断；语义相近但用词不同的记录会转人工而不是自动纳入。
