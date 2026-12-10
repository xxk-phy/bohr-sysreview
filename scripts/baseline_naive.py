#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""baseline_naive.py —— 对照用的「基础做法」实现。

目的：给 comparison.md 一个真实跑出来的对照，而不是填一排 0。
做法刻意保持「基础 Agent 的常见路径」：
  1. 拿到同一批案例原始响应；
  2. 用研究问题的词面 token 直接过滤题名/摘要；
  3. 不去重、不留理由码、不做质量评价、不编证据编号；
  4. 输出一段式总结。

它跑同一个 /input/case.json，指标由本脚本自己统计，srv_flow.py 读取
baseline.json 里的实测值填进对照表。

单独运行：
    python scripts/baseline_naive.py --case /input/case.json --out /app/output
"""

import argparse
import json
import os
import re
import time

STOP = set("""a an the of and or to in on for with without from by as at is are be this that
these those we our study studies effect effects role impact using based between among
under over into via not no than more less can may could should would also both each
""".split())


def s(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x) for x in v)
    return str(v)


def toks(text):
    return [t for t in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}", s(text).lower())
            if t not in STOP and len(t) > 1]


def walk(node, out, depth=0):
    """递归找记录：任何带 title 的 dict 视为一条题录。"""
    if depth > 8 or node is None:
        return
    if isinstance(node, list):
        for x in node:
            walk(x, out, depth + 1)
        return
    if isinstance(node, dict):
        if node.get("title") or node.get("题名"):
            out.append(node)
            return
        for v in node.values():
            if isinstance(v, (dict, list)):
                walk(v, out, depth + 1)


def load_case(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def compute(case, records=None):
    """返回基础做法的实测指标 + 它自己的产物（用于对照复核）。

    records 由调用方传入时，两边就是同一份记录集（只差后续流程），
    这是公平对照的前提；单独运行时用本脚本自带抽取做近似。
    """
    t0 = time.time()
    if records is None:
        raws = []
        for k, v in case.items():
            if isinstance(v, (list, dict)) and k not in ("output_contract", "reference_set"):
                walk(v, raws)
    else:
        raws = list(records)
    # 同一篇被多个来源返回时，基础做法不做合并
    q = s(case.get("research_question") or case.get("question") or case.get("问题"))
    qt = set(toks(q))
    picked = []
    for r in raws:
        blob = s(r.get("title")) + " " + s(r.get("abstract") or r.get("summary") or r.get("摘要"))
        hits = sum(1 for t in qt if t in blob.lower())
        if hits >= max(1, len(qt) // 6):
            picked.append({"title": s(r.get("title")), "doi": s(r.get("doi")),
                           "year": s(r.get("year") or r.get("issued")), "hits": hits})
    elapsed = round(time.time() - t0, 3)
    summary = ("围绕" + (q or "该研究问题") + "，共获得 " + str(len(raws)) + " 条题录，"
               "按关键词匹配保留 " + str(len(picked)) + " 条。"
               "总体看，相关研究集中在上述方向，证据以观察性研究为主，结论存在异质性。"
               if raws else "未获得可用题录。")
    return {
        "method": "一次检索 + 词面过滤 + 一段式总结（无去重、无理由码、无质量评价、无证据编号）",
        "records_returned": len(raws),
        "records_after_filter": len(picked),
        "screening_rounds": 0,
        "records_with_reason": 0,
        "records_with_quality": 0,
        "traceable_locations": 0,
        "claims_with_citation": 0,
        "elapsed_sec": elapsed,
        "summary": summary,
        "picked": picked[:200],
        "included_keys": sorted({(p["title"] or "").strip().lower() for p in picked if p["title"]}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    case = load_case(a.case)
    recs = None
    try:
        import importlib.util as _ilu
        _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "srv_flow.py")
        _spec = _ilu.spec_from_file_location("srv_flow_for_baseline", _p)
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        recs, _ = _mod.collect(case)
    except Exception:
        recs = None
    m = compute(case, recs)
    path = os.path.join(a.out, "baseline.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
    print("baseline -> " + path)
    print("records=" + str(m["records_returned"]) + " kept=" + str(m["records_after_filter"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
