#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增量复查演示：50 条题录跑一次全量 → 改 1 篇摘要 → 只复查这 1 条，并与全量结果逐条比对。

用法：
    python scripts/demo_delta.py --work _demo
    python scripts/demo_delta.py --case examples/case_example.json --work _demo   # 案例无摘要时自动改用合成题录

产物：
    <work>/case_v1.json        原始案例（50 条）
    <work>/case_v2.json        改过 1 篇摘要的案例
    <work>/prev/               原案例的全量产物（上一轮基线）
    <work>/delta/              增量产物：decisions_final.csv / delta_report.json / validation_delta.json
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import srv_flow as F  # noqa: E402

TOPICS = [
    "Quantum Fisher information flow in open quantum systems",
    "Non-Markovian decoherence and parameter estimation",
    "Entanglement dynamics under structured noise",
    "Master equation approaches to metrology",
    "Fisher information rate identities for encoded generators",
    "Dephasing channels and precision limits",
    "Dissipation-assisted quantum sensing",
    "Time-local master equations and divisibility",
]

DESIGNS = [
    ("randomized controlled trial", 128, "placebo-controlled"),
    ("cohort study", 64, "adjusted for age and sex"),
    ("case-control study", 42, "matched controls"),
    ("theoretical analysis", 0, "no empirical sample"),
    ("meta-analysis", 317, "pooled across 12 studies"),
]


def synth_case(n=50):
    items = []
    for i in range(n):
        topic = TOPICS[i % len(TOPICS)]
        design, sample, ctrl = DESIGNS[i % len(DESIGNS)]
        abstract = (
            f"{topic}. We report a {design} with {sample or 'no'} participants ({ctrl}). "
            "The observed Fisher information increases monotonically with the encoding time, "
            "and decoherence reduces the achievable precision bound."
        )
        if i % 7 == 0:
            abstract += " A null result is reported for the low-noise regime."
        items.append({
            "title": f"{topic} (study {i + 1})",
            "abstract": abstract,
            "year": 2018 + (i % 6),
            "doi": f"10.9999/demo.{i + 1:03d}",
            "authors": [{"family": "Demo"}],
            "venue": "Demo Journal",
        })
    return {
        "case_id": "delta_demo_050",
        "research_question": "quantum fisher information flow in open quantum systems and decoherence",
        "crossref": {"items": items},
        "output_contract": {"must_include": ["prisma", "screening"]},
    }


def has_abstract(case):
    hits = []

    def walk(node, depth=0):
        if depth > 5 or node is None:
            return
        if isinstance(node, dict):
            if node.get("abstract"):
                hits.append(node)
                return
            for v in node.values():
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node:
                walk(v, depth + 1)

    walk(case)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="")
    ap.add_argument("--work", default="_demo")
    a = ap.parse_args()

    os.makedirs(a.work, exist_ok=True)
    case = None
    if a.case and os.path.exists(a.case):
        loaded = F.load_json(a.case, {}) or {}
        if len(has_abstract(loaded)) >= 5:
            case = loaded
            source = os.path.basename(a.case)
        else:
            source = "synth_050 (示例案例无摘要)"
    else:
        source = "synth_050"
    if case is None:
        case = synth_case(50)

    v1_path = os.path.join(a.work, "case_v1.json")
    with open(v1_path, "w", encoding="utf-8") as f:
        json.dump(case, f, ensure_ascii=False, indent=2)

    case_v2 = copy.deepcopy(case)
    target = has_abstract(case_v2)[0]
    target["abstract"] = (target.get("abstract") or "") + (
        " In the updated version the authors add a controlled comparison with 128 participants "
        "and report adjusted effect estimates."
    )
    v2_path = os.path.join(a.work, "case_v2.json")
    with open(v2_path, "w", encoding="utf-8") as f:
        json.dump(case_v2, f, ensure_ascii=False, indent=2)

    prev_out = os.path.join(a.work, "prev")
    os.makedirs(prev_out, exist_ok=True)
    F.run(v1_path, prev_out, prev_out)

    delta_out = os.path.join(a.work, "delta")
    os.makedirs(delta_out, exist_ok=True)
    report, vrep = F.delta_run(v1_path, v2_path, prev_out, a.work, delta_out, verify_full=True)

    print(json.dumps({
        "case_source": source,
        "records_total": report["records_total"],
        "rechecked": report["rechecked"],
        "rechecked_rids": report["rechecked_rids"],
        "changed": report["changed"],
        "reused_rows": report["reused_rows"],
        "consistent_with_full": report["consistency"].get("identical"),
        "mismatches": report["consistency"].get("mismatches"),
        "validation_passed": vrep["passed"],
        "out": os.path.abspath(delta_out),
    }, ensure_ascii=False, indent=2))
    return 0 if vrep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
