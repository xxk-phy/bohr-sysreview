# bohr-sysreview — 系统性文献综述 Skill

参赛作品：玻尔 AI 产品挑战赛 2026 年 12 月赛 · 系统综述题（`challenge-51977f9b`）

一句话：把「研究问题 → 检索式 → 两轮筛选 → 质量评价 → 带证据回链的综述」做成一条可复跑、可逐条回查的确定性流程，运行期不调用模型。

## 直接看这几个文件

| 你想确认什么 | 打开 |
|---|---|
| 这东西怎么用、什么时候用 | [`SKILL.md`](SKILL.md) |
| 好任务 / 好作品 / 好效果 | [`SUBMISSION.md`](SUBMISSION.md) |
| 方法、量表、异常降级表 | [`docs/method.md`](docs/method.md) |
| 主引擎（单文件，纯标准库） | [`scripts/srv_flow.py`](scripts/srv_flow.py) |
| 对照用的基础做法实现 | [`scripts/baseline_naive.py`](scripts/baseline_naive.py) |
| 复现入口 | [`src/reproduce.py`](src/reproduce.py) |
| 示例输入 | [`examples/case_example.json`](examples/case_example.json) |

## 跑一遍

```bash
python scripts/srv_flow.py all --case examples/case_example.json --work ./work --out ./output
```

输出 12 个文件：`result.json`、`protocol.json`、`screening_round1.csv`、`screening_round2.csv`、
`prisma.json`、`quality.csv`、`evidence.csv`、`synthesis.md`、`rubric_map.json`、`validation.json`、
`comparison.md`、`baseline.json`。

先看 `validation.json#passed`。为 false 按 `failed[].detail` 修，不要直接交。

## 示例案例上的实测（同一份 case.json，两边各跑一次）

| 指标 | 基础做法 | 本 Skill |
|---|---|---|
| 筛选轮次 | 0 | 2 |
| 带理由码的筛选记录 | 0 | 18 |
| 带质量评价的纳入研究 | 0 | 7 |
| 可回链的证据定位 | 0 | 7 |
| 带 [S##] 的论断行数 | 0 | 18 |
| 纳入集重合度（Jaccard） | 80.0% | 基准 |

PRISMA：识别 10 → 去重 1 → 筛读 9 → 全文评估 9 → 纳入 7、待人工 2，`arithmetic_ok=true`。

## 边界

- 只读题录与摘要，不读全文；质量评价是摘要级筛查，不是正式 RoB。
- 相关性判定是词面覆盖，不是语义判断；语义相近但用词不同的记录转人工，不自动纳入。
- 结论只覆盖案例材料范围，不外推到未检索数据库或未发表研究。

## 许可

MIT，见 [`LICENSE`](LICENSE)。
