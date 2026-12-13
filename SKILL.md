---
name: bohr-sysreview
description: 系统性文献综述。把研究问题拆成检索要素并生成各库检索式，按条款化纳排标准做两轮筛选（题录/摘要 + 全文代理），逐条留理由码与判定人，按四维量表做质量评价，输出带 [S##] 证据编号与来源定位的证据表、PRISMA 计数、冲突证据与研究空白。适用于需要可复跑、可回链的系统综述或证据综合任务。
---

# 系统性文献综述（Systematic Review）

## 解决什么

综述最容易坏在四个地方：检索式退化成一个关键词串；纳排标准在筛选途中被悄悄放宽；排除理由缺失，纳入集无法重算；综述里的论断找不到回链。结果是文档像综述，却进不了真实科研流程。

本 Skill 把这条链路做成可复跑的五段：

1. **检索式**：研究问题拆成 对象 / 作用或方法 / 结果与限定 三组要素，按各库语法生成布尔检索式，写明字段、时间、语言与每段意图；
2. **纳排标准**：I1–I5 纳入、E1–E6 排除，条款化、带优先级（E4 先去重、E5 只降级不排除）；
3. **筛选记录**：题录/摘要轮 + 全文代理轮，逐条给结论、理由码、判定人，PRISMA 计数算术自洽；
4. **质量评价**：设计明确性 / 样本量 / 对照与混杂 / 报告完整性 四维 0–2 分，总分为 A/B/C，附依据片段；
5. **证据综合**：证据表逐条给方向、效应句、定位；综述每条论断带 [S##]，冲突与空白单独成节。

## 何时用 / 不用

用：系统综述、范围综述、证据综合、纳排流程、质量评价、研究空白分析。
不用：单篇精读翻译、论文润色、替代学术审查做事实核验。

## 30 秒上手

```bash
SKILL_DIR=/skills/weekly-skill
[ -f "$SKILL_DIR/scripts/srv_flow.py" ] || SKILL_DIR=$(dirname "$(dirname "$(find / -name srv_flow.py -path '*/scripts/*' 2>/dev/null | head -1)")")
PY=python3; command -v python3 >/dev/null 2>&1 || PY=python

"$PY" "$SKILL_DIR/scripts/srv_flow.py" all --case /input/case.json --work /app/work --out /app/output
```

先看 `validation.json` 的 `passed`；为 false 按 `failed[].detail` 修，不要直接交。

## 输入

- `/input/case.json`：`research_question` / 各库原始响应（`crossref`、`pubmed`、`openalex` 等，列表或文件路径）/ `output_contract` / `reference_set`（可选）。
- 形状未知也能跑：递归识别 `records / results / candidates / corpus / hits / studies / papers` 等键，遇到带 title/doi/abstract 的 dict 即收为记录。

## 输出（/app/output）

| 文件 | 内容 |
|---|---|
| `result.json` | 主交付：case_id、PRISMA、纳入研究、综合摘要、不确定性、契约回显 |
| `protocol.json` | 研究问题、三组要素、各库检索式原文、时间语言限制、I/E 条款与优先级 |
| `screening_round1.csv` | 题录/摘要轮：逐条分数、结论、理由码、判定人 |
| `screening_round2.csv` | 全文代理轮：摘要长度、结论、理由码、判定人 |
| `prisma.json` | 识别/去重/筛读/全文评估/纳入/待人工，含 duplicates 与 arithmetic_ok |
| `quality.csv` | 四维得分、总分、A/B/C、依据片段 |
| `evidence.csv` | 证据表：方向、效应句、来源库/记录/字段定位、质量等级 |
| `synthesis.md` | 综述 9 节：检索、PRISMA、纳入特征、逐条证据矩阵、研究空白、边界、复跑步骤、参考集回测、排除原因汇总；每条论断带 [S##] |
| `comparison.md` | 与基础做法的实测对照：同一份 case.json、同一台机器各跑一次，两边数字都由脚本自报 |
| `baseline.json` | 基础做法的完整产物与指标，供对照复核 |
| `rubric_map.json` | 评分维度与五方向 → 文件字段 |
| `validation.json` | 13 项自检 |
| `reference_check.json` | 参考集回测：逐条 ref_id / matched_rid / status / reason_code、召回率、补检索清单 |
| `exclusions.csv` | 按轮次×理由码的排除汇总（条数 + 示例题名） |
| `prisma_flow.mmd` | PRISMA 流程图（Mermaid），数字直接取 `prisma.json`，可渲染可核对 |

## 增量复查（v1.2）

题库每补一条摘要就全量重跑，是系统综述最费人的环节。v1.2 加了 `delta` 子命令：按记录内容哈希（题名+摘要+年份+DOI）比对上一轮案例，只有哈希变了或新增的题录重新判定，其余逐字复用上一轮 `screening_round1/2.csv` 的结论与理由码。

```bash
"$PY" "$SKILL_DIR/scripts/srv_flow.py" delta \
  --prev-case /input/case_v1.json --prev-out /app/prev_output \
  --case /input/case_v2.json --work /app/work --out /app/output
```

产物：`decisions_final.csv`（每行 `reused=recheck|reuse` 标明是否重判）、`delta_report.json`（复查了哪几条、复用了多少、增删条数）、`validation_delta.json`（3 项自检）。默认还会跑一次全量做对拍，把两边的逐条决定比对后写进 `delta_report.json#consistency`；`--no-verify` 可关掉对拍。

实测（`scripts/demo_delta.py`，50 条题录）：只改 1 篇摘要 → 复查 1 条、复用 49 条、与全量逐条一致（mismatches=0）。

## 参考集回测（v1.3）

案例里给了 `reference_set`（金标参考）时，v1.3 把它当“考场答案”，不再当候选：

- 候选池里剔除参考集对象，只在筛选结束后拿它回测；
- 按 DOI 优先、题名归一化兜底做匹配，逐条给出 `included / manual / excluded / missing` 与理由码；
- 算召回率，把 `missing` 的参考题名直接转成 `gap_queries` 补检索清单；
- 结果写 `reference_check.json`，并在 `synthesis.md` 第 8 节复述；`validation.json` 增加一项“参考集回测已生成”。
- `prisma.json` 同时记 `reference_set_heldout`（留出条数）与 `identified_raw_candidates`（原始候选总数），保证“输入若干条、为何只筛若干条”当场可对账；若留出后候选不足 3 条，判为参考集即候选池，自动退回普通模式并把留出记 0。

随包示例（4 条候选、6 篇参考）：纳入 3、候选池缺 3，召回 0.5，`gap_queries` 列出缺的 3 篇题名。召回低不是遮起来，而是变成可执行的补检索动作。

## 排除原因汇总与流程图（v1.4）

- 每轮排除按理由码（E1–E6）汇总成 `exclusions.csv`：轮次 / 理由码 / 条数 / 示例题名；
- `synthesis.md` 第 9 节复述同一张表，读者不必翻 CSV；
- `prisma_flow.mmd` 用 Mermaid 画 PRISMA 流程，数字直接取 `prisma.json`，改流程不改图就会对不上；
- 两轮筛选的"转人工"条件收紧：只有元数据、题名零命中的记录不再占用人工复核（按 E1 排除）；撤稿/更正/评论/社论按 E3 硬排除；
- `validation.json` 增加"PRISMA 流程图与排除汇总已生成"，现共 13 项。

## 判定口径

- 相关性：题名覆盖 0.6 + 摘要覆盖 0.4；题名 ≥0.34 或总分 ≥0.30 进纳入候选，0.12–0.30 转人工，其余按 E1 排除。
- 去重：DOI 精确 → 题名词序 + 年份；重复的预印本/正式版合并，保留 `duplicates`。
- 缺摘要：题名强命中则降级纳入并标 C（证据仅题名）；题名弱则转人工，不直接排除。
- 质量：D1 设计 0–2、D2 样本量 0–2、D3 对照 0–2、D4 报告 0–2；≥7 A，4–6 B，≤3 C。
- 证据方向：positive / null / negative / unreported，按摘要效应句判定，原句入 `effect_text`。
- 冲突：正向与无显著并存时单列，注明"摘要层面无法裁定，需读全文"。

## 异常与边界

- 候选为空、库不可用、缺摘要、缺年份、单源记录：都写进 `prisma.json` / `result.json`，退出码仍为 0。
- 只读题录与摘要，不读全文；质量评价是摘要级筛查，不是正式 RoB。
- 不做语言外推、不做未发表研究推断；结论只覆盖案例材料范围。
- 运行期不调用模型：`model_requests: 0`，同一输入重复运行结果一致。
