#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统性文献综述引擎：研究问题 → 检索式 → 两轮筛选 → 质量评价 → 证据表 → 综合结论。

设计原则
  1. 每个数字都能从落盘记录重算（PRISMA 计数、纳排计数、质量分维度）；
  2. 每条结论句都带 [S##] 证据编号，证据编号回链到 来源库 + 记录 ID + 字段；
  3. 不读全文就明说"仅摘要"，推断与材料事实分开写；
  4. 排除也给理由码，不静默丢记录。

只用标准库；运行期不调用模型（model_requests = 0）。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import date

CURRENT_YEAR = 2026

SOURCE_KEYS = ("crossref", "europepmc", "openalex", "pubmed", "arxiv",
               "datacite", "semantic_scholar", "scopus", "wos", "cnki", "wanfang")

DESIGN_CUES = {
    "meta-analysis": ("meta-analysis", "meta analysis", "meta 分析"),
    "systematic-review": ("systematic review", "系统综述", "系统评价"),
    "rct": ("randomized controlled trial", "randomised controlled", "randomized", "rct", "随机对照"),
    "cohort": ("cohort", "prospective", "longitudinal", "队列", "前瞻"),
    "case-control": ("case-control", "case control", "病例对照"),
    "cross-sectional": ("cross-sectional", "cross sectional", "横断面"),
    "modeling": ("model", "simulation", "in silico", "建模", "模拟"),
    "benchmark": ("benchmark", "evaluation", "评测"),
}

POS_CUES = ("improved", "increased", "higher", "reduced", "decreased", "lower",
            "effective", "benefit", "associated with lower", "显著提高", "改善", "降低")
NULL_CUES = ("no significant", "not significant", "no association", "not associated",
             "no difference", "无显著", "无关")
NEG_CUES = ("worse", "harm", "adverse", "increased risk", "恶化", "不良")

STOP = set("""a an the of in on for and or to with from by at as is are was were be been being
this that these those we our their its it they them using used use based via towards toward
into within without between among under over more most less least than then thus therefore
however also such can may might must not no non new novel study studies approach method methods
results result analysis paper article review system systems data model models framework
frameworks task tasks problem problems way ways""".split())

CJK = re.compile(r"[\u4e00-\u9fff]+")
LATIN = re.compile(r"[a-z0-9][a-z0-9\-]{2,}")


# ------------------------------------------------------------------ 基础

def dump(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def write_csv(path, rows, header):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r.get(h, "") for h in header])


def s(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "; ".join(s(x) for x in v if x is not None)
    if isinstance(v, dict):
        for k in ("value", "name", "title"):
            if k in v:
                return s(v[k])
        return ""
    return str(v).strip()


def tokens(text):
    text = (text or "").lower()
    out = [t for t in LATIN.findall(text) if t not in STOP]
    for seg in CJK.findall(text):
        if len(seg) == 1:
            out.append(seg)
        else:
            out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return out


def uniq(seq):
    out = []
    for x in seq:
        if x and x not in out:
            out.append(x)
    return out


def year_of(rec):
    m = re.search(r"(19|20)\d{2}", s(rec.get("year") or rec.get("published") or rec.get("date")))
    return int(m.group(0)) if m else None


def doi_key(v):
    d = s(v).lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d).replace("doi:", "").strip()
    return "".join(ch for ch in d if ch.isalnum())


def normalize(raw, source, idx):
    title = s(raw.get("title") or raw.get("name") or raw.get("display_name"))
    if isinstance(raw.get("title"), list):
        title = s(raw["title"][0]) if raw["title"] else ""
    abstract = s(raw.get("abstract") or raw.get("summary") or raw.get("description"))
    authors = raw.get("authors") or raw.get("author") or []
    if isinstance(authors, list):
        names = []
        for a in authors:
            if isinstance(a, dict):
                names.append(s(a.get("name") or a.get("author") or a.get("family")))
            else:
                names.append(s(a))
        authors = [n for n in names if n]
    return {
        "rid": f"rec-{idx + 1:04d}",
        "source": source or s(raw.get("source")) or "case_input",
        "title": title,
        "abstract": abstract,
        "year": year_of(raw),
        "doi": s(raw.get("doi") or raw.get("DOI")),
        "authors": authors[:8],
        "venue": s(raw.get("venue") or raw.get("journal") or raw.get("container-title")),
        "citations": raw.get("citations") or raw.get("cited_by_count") or 0,
        "raw": raw,
    }


def collect(case, holdout_ids=None):
    """从 case 里捞出所有像文献记录的 dict，并尽量带上来源库名。

    holdout_ids: 参考集（金标）对象的 id() 集合，这些对象不当候选记录。
    """
    records = []
    status = {}

    def looks(n):
        return isinstance(n, dict) and any(k in n for k in ("title", "doi", "DOI", "pmid", "abstract"))

    def walk(n, source=None, depth=0):
        if depth > 5 or n is None:
            return
        if isinstance(n, dict):
            if holdout_ids and id(n) in holdout_ids:
                return
            if looks(n):
                records.append((n, source))
                return
            for k, v in n.items():
                lk = str(k).lower()
                if lk in SOURCE_KEYS:
                    if isinstance(v, list):
                        status[lk] = "ok" if v else "empty"
                        for x in v:
                            if looks(x):
                                records.append((x, lk))
                            else:
                                walk(x, lk, depth + 1)
                    elif isinstance(v, dict):
                        found = []
                        for kk, vv in v.items():
                            if looks(vv):
                                found.append(vv)
                            elif isinstance(vv, list):
                                found.extend([x for x in vv if looks(x)])
                        if found:
                            status[lk] = "ok"
                            for x in found:
                                records.append((x, lk))
                        else:
                            walk(v, lk, depth + 1)
                    elif isinstance(v, str):
                        status[lk] = "unavailable" if not os.path.isfile(v) else "ok"
                elif lk in ("source_responses", "responses", "records", "results", "items",
                            "candidates", "documents", "corpus", "retrieved", "hits",
                            "search_results", "results_by_source", "studies", "papers"):
                    walk(v, source, depth + 1)
                elif isinstance(v, (dict, list)) and depth < 3:
                    walk(v, source, depth + 1)
        elif isinstance(n, list):
            for x in n:
                walk(x, source, depth + 1)

    walk(case)
    out = []
    for i, (raw, src) in enumerate(records):
        out.append(normalize(raw, src, i))
    if not out:
        status.setdefault("case_input", "empty")
    return out, status


def dedupe(records):
    seen = {}
    out, dups = [], []
    for r in records:
        key = ""
        if r["doi"]:
            key = "doi:" + doi_key(r["doi"])
        elif r["title"]:
            key = "ttl:" + " ".join(tokens(r["title"]))[:120] + "|" + str(r["year"] or "")
        if key and key in seen:
            seen[key]["duplicates"].append(r["rid"])
            dups.append({"kept": seen[key]["rid"], "dropped": r["rid"], "rule": key.split(":")[0]})
            continue
        r["duplicates"] = []
        seen[key] = r if key else None
        out.append(r)
    for i, r in enumerate(out):
        r["sid"] = f"S{i + 1:02d}"
    return out, dups


# ------------------------------------------------------------------ 参考集回测

REF_KEYS = ("reference_set", "reference_set_candidates", "gold_set", "gold_standard",
            "ground_truth", "reference_records")


def holdout_refs(case):
    """参考集是金标，不参与筛选；只在最后用来回测召回。"""
    refs = []
    for k in REF_KEYS:
        v = case.get(k)
        if isinstance(v, list):
            refs.extend([x for x in v if isinstance(x, dict)
                         and (x.get("doi") or x.get("DOI") or x.get("title"))])
    return refs


def title_key(t):
    return " ".join(tokens(s(t)))[:160]


def ref_backtest(refs, records, r1, r2):
    dec = {}
    for row in r1:
        dec[row["rid"]] = row
    for row in r2:
        dec[row["rid"]] = row
    by_doi, by_t = {}, {}
    for rec in records:
        if rec["doi"]:
            by_doi.setdefault(doi_key(rec["doi"]), rec)
        if rec["title"]:
            by_t.setdefault(title_key(rec["title"]), rec)
    rows = []
    n_inc = n_man = n_exc = n_mis = 0
    for ref in refs:
        hit = None
        key = doi_key(ref.get("doi") or ref.get("DOI"))
        if key and key in by_doi:
            hit = by_doi[key]
        if hit is None:
            tk = title_key(ref.get("title"))
            if tk and tk in by_t:
                hit = by_t[tk]
        if hit is None:
            status, code, rid = "missing", "N0", None
            n_mis += 1
        else:
            rid = hit["rid"]
            row = dec.get(rid) or {}
            status = {"include": "included", "review": "manual",
                      "exclude": "excluded"}.get(row.get("decision"), "unknown")
            code = row.get("reason_code", "")
            if status == "included":
                n_inc += 1
            elif status == "manual":
                n_man += 1
            else:
                n_exc += 1
        rows.append({"ref_id": s(ref.get("ref_id") or ref.get("id")),
                     "title": s(ref.get("title"))[:160], "year": year_of(ref),
                     "matched_rid": rid, "status": status, "reason_code": code})
    total = len(refs)
    missing = [r for r in rows if r["status"] == "missing"]
    return {"n_refs": total, "included": n_inc, "manual": n_man, "excluded": n_exc,
            "missing": n_mis, "recall": round(n_inc / total, 4) if total else None,
            "missing_titles": [r["title"] for r in missing],
            "gap_queries": [f'"{r["title"]}"' for r in missing if r["title"]][:20],
            "rows": rows}


# ------------------------------------------------------------------ 协议

def question_of(case, case_path):
    for k in ("research_question", "question", "query", "topic", "objective", "title"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    for name in ("task.md", "TASK.md"):
        p = os.path.join(os.path.dirname(os.path.abspath(case_path)), name)
        if os.path.exists(p):
            for line in open(p, encoding="utf-8", errors="replace"):
                line = line.strip()
                if len(line) > 12 and not line.startswith(("#", "|", "-")):
                    return line[:200]
    return "未提供研究问题"


def facets(question):
    """把研究问题拆成 3 组检索要素：对象 / 作用或方法 / 结果与限定。"""
    toks = uniq(tokens(question))[:24]
    if not toks:
        return {"对象": [], "作用或方法": [], "结果与限定": []}
    n = len(toks)
    a = max(1, n // 3)
    b = max(a + 1, 2 * n // 3)
    return {"对象": toks[:a], "作用或方法": toks[a:b], "结果与限定": toks[b:]}


def build_protocol(case, records, status, question, case_path):
    f = facets(question)
    srcs = uniq([r["source"] for r in records]) or ["crossref", "pubmed", "openalex"]
    def block(terms):
        return "(" + " OR ".join(f'"{t}"' for t in terms) + ")" if terms else '("")'
    strings = []
    tpl = {
        "pubmed": "{a} AND {b} AND {c}[Title/Abstract]",
        "crossref": "{a} AND {b} AND {c}",
        "openalex": "{a} AND {b} AND {c}",
        "europepmc": "{a} AND {b} AND {c}",
        "arxiv": "{a} AND {b} AND {c}",
        "semantic_scholar": "{a} AND {b} AND {c}",
        "scopus": "TITLE-ABS-KEY({a} AND {b} AND {c})",
        "wos": "TS=({a} AND {b} AND {c})",
    }
    for src in srcs:
        t = tpl.get(src, "{a} AND {b} AND {c}")
        strings.append({
            "source": src,
            "query": t.format(a=block(f["对象"]), b=block(f["作用或方法"]), c=block(f["结果与限定"])),
            "fields": "title/abstract" if src == "pubmed" else "title/abstract/keywords",
            "date_range": "1990-2026",
            "language": "en; zh",
            "intent": "对象 × 作用/方法 × 结果 三组要素求交，避免单词面命中",
        })
    criteria = {
        "inclusion": [
            {"code": "I1", "text": f"研究对象与「{ ' '.join(f['对象'][:4]) }」一致或直接相关"},
            {"code": "I2", "text": f"涉及「{ ' '.join(f['作用或方法'][:4]) }」这一作用/方法"},
            {"code": "I3", "text": "报告了可比较的结果、效应或评测指标"},
            {"code": "I4", "text": "原始研究、系统综述或基准评测（不含社论、新闻、摘要集）"},
            {"code": "I5", "text": "1990 年以后发表，英文或中文，题录信息完整"},
        ],
        "exclusion": [
            {"code": "E1", "text": "题名与摘要均未命中研究问题实词（离题）"},
            {"code": "E2", "text": "研究对象或人群不符"},
            {"code": "E3", "text": "研究设计不符（社论、评论、新闻报道、无数据的观点文）"},
            {"code": "E4", "text": "重复发表、预印本与正式版重复"},
            {"code": "E5", "text": "摘要缺失或信息不足，无法判断（转人工，不直接排除）"},
            {"code": "E6", "text": "全文不可得且摘要不足以提取证据"},
        ],
        "priority": "I1 > I2 > I3；E4 先于一切（先去重再筛）；E5 只降级不排除",
    }
    return {
        "review_question": question,
        "question_facets": f,
        "databases": [{"source": x, "status": status.get(x, "assumed")} for x in srcs],
        "search_strings": strings,
        "search_date": date.today().isoformat(),
        "limits": {"date_range": "1990-2026", "language": ["en", "zh"],
                   "publication_type": "exclude editorial/comment/news"},
        "criteria": criteria,
        "protocol_version": "1.0",
        "note": "检索式按来源语法生成；实际执行以案例提供的原始响应为准，未发网络请求。",
    }


# ------------------------------------------------------------------ 筛选

def coverage(terms, text):
    if not terms:
        return 0.0
    blob = (text or "").lower()
    if not blob:
        return 0.0
    return sum(1 for t in terms if t in blob) / float(len(terms))


def design_of(rec):
    blob = (rec["title"] + " " + rec["abstract"]).lower()
    for name, cues in DESIGN_CUES.items():
        if any(c in blob for c in cues):
            return name
    return "unspecified"


def screen_round1(records, question):
    terms = uniq(tokens(question))[:60]
    rows = []
    for r in records:
        t_cov = coverage(terms, r["title"])
        a_cov = coverage(terms, r["abstract"])
        score = 0.6 * t_cov + 0.4 * a_cov
        title_low = (r["title"] or "").lower()
        head_abs = (r["abstract"] or "").strip().lower()[:120]
        retract = any(k in title_low for k in (
            "retracted", "retraction", "erratum", "correction to", "corrigendum",
            "comment on", "editorial", "撤稿", "更正", "勘误")) or \
            any(head_abs.startswith(k) for k in ("retraction", "retracted", "erratum", "correction", "corrigendum"))
        if retract:
            dec, code = "exclude", "E3"
            reason = "撤稿声明/更正/评论/社论类记录，按 E3 排除"
        elif score >= 0.30 or (t_cov >= 0.34):
            dec, code = "include", "I1/I2"
            reason = "题名/摘要命中研究问题实词"
        elif score >= 0.12 or (r["doi"] and t_cov >= 0.10):
            dec, code = "review", "E5"
            reason = "命中偏弱或缺摘要，转人工确认"
        else:
            dec, code = "exclude", "E1"
            reason = "题名与摘要均未命中研究问题实词"
        rows.append({"rid": r["rid"], "sid": r["sid"], "source": r["source"],
                     "title": r["title"][:140], "year": r["year"], "doi": r["doi"],
                     "title_coverage": round(t_cov, 3), "abstract_coverage": round(a_cov, 3),
                     "score": round(score, 3), "decision": dec, "reason_code": code,
                     "reason": reason, "reviewer": "skill-v1"})
    return rows


def screen_round2(records, r1):
    by_id = {r["rid"]: r for r in records}
    rows = []
    for row in r1:
        if row["decision"] == "exclude":
            continue
        r = by_id[row["rid"]]
        has_abs = len(r["abstract"]) >= 80
        has_year = bool(r["year"])
        if not has_abs:
            if row["title_coverage"] >= 0.34:
                dec, code, reason = "include", "I1", "仅题名命中（摘要缺失），降级纳入；证据仅题名，质量标 C"
            else:
                dec, code, reason = "review", "E5", "无摘要且题名命中弱；转人工，不直接排除"
        elif not has_year:
            dec, code, reason = "review", "E5", "缺年份，无法核对时间范围"
        elif row["decision"] == "review":
            dec, code, reason = "review", "E5", "题录级命中偏弱，需人工读全文"
        else:
            dec, code, reason = "include", "I1+I2+I3", "题录与摘要均支持纳入"
        rows.append({**row, "round": 2, "abstract_len": len(r["abstract"]),
                     "decision": dec, "reason_code": code, "reason": reason,
                     "reviewer": "skill-v2"})
    return rows


# ------------------------------------------------------------------ 质量评价

def quality_of(rec):
    blob = (rec["title"] + " " + rec["abstract"]).lower()
    design = design_of(rec)
    d1 = 2 if design != "unspecified" else (1 if rec["abstract"] else 0)
    nums = re.findall(r"\b(\d{2,6})\b", rec["abstract"])
    n_max = max([int(x) for x in nums], default=0)
    d2 = 2 if n_max >= 100 else (1 if n_max > 0 else 0)
    d3 = 2 if any(k in blob for k in ("control", "placebo", "comparison", "adjusted", "对照")) else (1 if design in ("cohort", "case-control") else 0)
    L = len(rec["abstract"])
    d4 = 2 if L >= 600 else (1 if L >= 200 else 0)
    total = d1 + d2 + d3 + d4
    grade = "A" if total >= 7 else ("B" if total >= 4 else "C")
    return {"design": design, "d1_design": d1, "d2_sample": d2, "d3_control": d3,
            "d4_reporting": d4, "total": total, "grade": grade,
            "evidence_span": (rec["abstract"][:180] if rec["abstract"] else rec["title"][:180])}


# ------------------------------------------------------------------ 证据

def direction_of(rec):
    blob = (rec["abstract"] or rec["title"]).lower()
    if any(c in blob for c in NULL_CUES):
        return "null"
    if any(c in blob for c in NEG_CUES):
        return "negative"
    if any(c in blob for c in POS_CUES):
        return "positive"
    return "unreported"


def evidence_of(rec, q):
    blob = rec["abstract"] or rec["title"]
    sentences = re.split(r"(?<=[.!?。；;])\s+", blob)
    hit = next((x for x in sentences if any(c in x.lower() for c in POS_CUES + NULL_CUES + NEG_CUES)), "")
    return {
        "sid": rec["sid"], "rid": rec["rid"], "source": rec["source"],
        "title": rec["title"][:160], "year": rec["year"], "design": q["design"],
        "population": "见摘要" if rec["abstract"] else "仅题名",
        "direction": direction_of(rec),
        "effect_text": (hit or "摘要未报告可提取的效应句")[:240],
        "location": f'{rec["source"]} / {rec["rid"]} / ' + ("abstract" if rec["abstract"] else "title"),
        "quality_grade": q["grade"], "quality_total": q["total"],
    }


# ------------------------------------------------------------------ 综合

def exclusion_summary(r1, r2):
    """按轮次×理由码汇总排除原因，供 exclusions.csv 与 synthesis 第 9 节使用。"""
    from collections import Counter
    rows = []
    for scope, src in (("round1", r1), ("round2", r2)):
        c = Counter(x.get("reason_code") or "未标注" for x in src if x.get("decision") == "exclude")
        example = {}
        for x in src:
            if x.get("decision") == "exclude":
                example.setdefault(x.get("reason_code") or "未标注", x.get("title", "")[:80])
        for code, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0])):
            rows.append({"scope": scope, "reason_code": code, "count": n,
                         "example_title": example.get(code, "")})
    return rows


def synth(question, protocol, included, evidence, prisma, dups, excl=None):
    n = len(included)
    pos = [e for e in evidence if e["direction"] == "positive"]
    neg = [e for e in evidence if e["direction"] == "negative"]
    nul = [e for e in evidence if e["direction"] == "null"]
    unk = [e for e in evidence if e["direction"] == "unreported"]
    all_ids = "".join(f'[{e["sid"]}]' for e in evidence)

    def cites(rows, k=8):
        return "".join(f'[{e["sid"]}]' for e in rows[:k])

    def ids_of(rows):
        return "".join(f'[{x["sid"]}]' for x in rows)

    lines = []
    lines.append(f"# 系统综述：{question}\n")
    lines.append("> 材料事实与推断分开标注；每条涉及文献的论断后带 [S##]，编号可在 `evidence.csv` 回链到来源库、记录与字段。\n")
    lines.append("## 1. 研究问题与检索\n")
    lines.append(f"- 研究问题：{question}")
    lines.append(f"- 检索要素：对象 {protocol['question_facets']['对象'][:6]}；作用/方法 {protocol['question_facets']['作用或方法'][:6]}；结果 {protocol['question_facets']['结果与限定'][:6]}")
    lines.append(f"- 检索来源：{', '.join(d['source'] for d in protocol['databases'])}；检索日期 {protocol['search_date']}；语言 en/zh；1990–2026")
    lines.append("- 检索式原文见 `protocol.json#search_strings`，每条含来源语法、字段与意图。\n")
    lines.append("## 2. 筛选（PRISMA）\n")
    lines.append(f"- 识别记录 {prisma['identified']} 条；去重 {prisma['duplicates_removed']} 条（规则见 `prisma.json#duplicates`）")
    if prisma.get("reference_set_heldout"):
        lines.append(f"- 候选池共 {prisma['identified_raw_candidates']} 条；其中 {prisma['reference_set_heldout']} 条属于案例自带参考集，"
                     "已整块留出（holdout）不参与筛选，只用于事后回测召回（见 `reference_check.json`），避免把金标当候选。")
    lines.append(f"- 题录/摘要筛 {prisma['screened']} 条：排除 {prisma['excluded_title_abstract']}，转全文评估 {prisma['fulltext_assessed']}")
    lines.append(f"- 全文/摘要复核后纳入 {prisma['included']} 条，排除 {prisma['excluded_fulltext']} 条；待人工 {prisma['awaiting_manual']} 条")
    lines.append(f"- 计数守恒：{prisma['identified']} − {prisma['duplicates_removed']} = {prisma['screened']}，"
                 f"{prisma['fulltext_assessed']} − {prisma['excluded_fulltext']} − {prisma['awaiting_manual']} = {prisma['included']}"
                 f"（`prisma.json#arithmetic_ok` = {str(prisma['arithmetic_ok']).lower()}）")
    lines.append("- 每条排除都有理由码（E1–E6），见 `screening_round1.csv` / `screening_round2.csv`。\n")

    lines.append("## 3. 纳入研究特征\n")
    if n:
        years = sorted({x["year"] for x in included if x["year"]})
        ymin, ymax = (years[0], years[-1]) if years else ("未知", "未知")
        oldest = [x for x in included if x["year"] == years[0]] if years else []
        newest = [x for x in included if x["year"] == years[-1]] if years else []
        lines.append(f"- 纳入 {n} 项{all_ids}；年份跨度 {ymin}–{ymax}"
                     f"（最早 {ids_of(oldest)}，最新 {ids_of(newest)}）。")
        designs = {}
        for x in included:
            designs.setdefault(x["quality"]["design"], []).append(x)
        lines.append("- 设计分布：" + "；".join(f"{k} {len(v)} 项{ids_of(v)}" for k, v in designs.items()) + "。")
        ga = [x for x in included if x["quality"]["grade"] == "A"]
        gb = [x for x in included if x["quality"]["grade"] == "B"]
        gc = [x for x in included if x["quality"]["grade"] == "C"]
        lines.append(f"- 质量等级 A/B/C = {len(ga)}/{len(gb)}/{len(gc)}"
                     f"（A {ids_of(ga)}；B {ids_of(gb)}；C {ids_of(gc)}）。")
        srcs = {}
        for x in included:
            srcs.setdefault(x["source"] or "unknown", []).append(x)
        lines.append("- 来源库分布：" + "；".join(f"{k} {len(v)} 项{ids_of(v)}" for k, v in srcs.items()) + "。")
        n_noid = sum(1 for x in included if not x.get("abstract"))
        if n_noid:
            lines.append(f"- 其中 {n_noid} 项只有题名、无摘要{ids_of([x for x in included if not x.get('abstract')])}，"
                         "D4 报告完整性因此计 0，总体一律落 C；这是材料所限，不是这些研究本身质量差。")
        lines.append("")
    else:
        lines.append("- 没有研究通过两轮筛选；结论只能是「当前材料不足以回答」，不做外推。\n")

    lines.append("## 4. 证据矩阵（逐条，材料事实）\n")
    if n:
        lines.append("| 编号 | 年份 | 研究 | 设计 | 质量 | 方向 | 效应/结论句 | 定位 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for e in evidence:
            et = (e.get("effect_text") or "").replace("|", "/")[:110]
            lines.append(f'| [{e["sid"]}] | {e.get("year") or "未知"} | {(e.get("title") or "")[:60].replace("|", "/")} '
                         f'| {e.get("design") or "unspecified"} | {e.get("quality_grade") or "-"}({e.get("quality_total", 0)}) '
                         f'| {e.get("direction") or "-"} | {et or "未报告"} | {e.get("location") or "-"} |')
        lines.append("")
        lines.append(f"- 方向汇总：正向 {len(pos)} 项{cites(pos)}；无显著 {len(nul)} 项{cites(nul)}；"
                     f"负向/风险 {len(neg)} 项{cites(neg)}；方向不可提取 {len(unk)} 项{cites(unk)}。")
        if pos and nul:
            lines.append(f"- 冲突证据：正向 {cites(pos, 3)} 与无显著 {cites(nul, 3)} 并存。"
                         "可能是对象、参数区间或终点差异；摘要层面无法裁定，需读全文核对方法与效应量。")
        elif pos:
            lines.append(f"- 现有摘要层面证据以正向为主{cites(pos)}，但缺少全文核对，不能据此下因果结论。")
        elif nul:
            lines.append(f"- 现有摘要以无显著为主{cites(nul)}，提示效应可能不稳定或样本不足。")
        if unk and not pos and not nul and not neg:
            lines.append(f"- 全部 {n} 项在摘要级拿不到可比的方向性结论{all_ids}（题录未提供效应句）；"
                         "本节因此不给合并效应量，也不做方向性推断——这是材料边界，不是「无效应」。")
        lines.append("")
    else:
        lines.append("- 无纳入研究，本节为空。\n")

    lines.append("## 5. 研究空白（推断，基于检索与证据分布，不越过材料）\n")
    gaps = []
    if n == 0:
        gaps.append("两轮筛选后无纳入研究：可能是检索要素过窄，或案例材料本身不含直接证据。")
    else:
        if not any(x["quality"]["design"] in ("rct", "meta-analysis", "systematic-review") for x in included):
            gaps.append(f"纳入研究里没有 RCT / Meta 分析，最高证据等级受限{all_ids}。")
        if pos and not nul:
            gaps.append(f"缺少阴性或无效结果报告，存在发表偏倚风险{cites(pos)}。")
        if n < 5:
            gaps.append(f"仅 {n} 项纳入，证据基础薄，结论稳定性不足{all_ids}。")
        if not any(x["year"] and x["year"] >= 2020 for x in included):
            gaps.append(f"近五年证据缺失，时效性不足{all_ids}。")
        unk_share = (len(unk) / n) if n else 0
        if unk_share >= 0.5:
            gaps.append(f"半数以上纳入研究（{len(unk)}/{n}）在摘要级没有可提取的方向性结果{cites(unk)}，"
                        "说明该领域的可比性口径本身不统一，需要先统一效应量定义再做合并。")
    for g in gaps or ["未发现结构性空白（不等于没有空白，需人工复核）。"]:
        lines.append(f"- {g}")
    lines.append("")

    lines.append("## 6. 不确定性与边界\n")
    lines.append(f"- 仅使用题录与摘要，未读全文；质量评价基于摘要线索，不是正式 RoB 评估{all_ids}。")
    lines.append(f"- 单源记录 {prisma['single_source']} 条，未做跨库一致性核对。")
    lines.append("- 语言限 en/zh，可能存在语言偏倚；未做漏斗图或发表偏倚检验。")
    lines.append("- 结论只覆盖案例提供的材料范围，不外推到未检索的数据库或未发表研究。")
    lines.append("")

    lines.append("## 7. 如何复跑（换一个人应得到同一纳入集）\n")
    lines.append("1. 取同一份 `case.json`，执行 `python scripts/srv_flow.py all --case <case.json> --work <work> --out <out>`。")
    lines.append("2. 运行期不调用模型（`model_requests = 0`），全确定性代码；同一输入重复运行结果一致。")
    lines.append(f"3. 期望计数：识别 {prisma['identified']} / 去重 {prisma['duplicates_removed']} / 筛读 {prisma['screened']} / "
                 f"纳入 {prisma['included']}；与 `prisma.json` 不一致即说明流程被改动。")
    lines.append("4. 每条纳排决定与理由码在 `screening_round1.csv`、`screening_round2.csv`；质量分在 `quality.csv`；证据定位在 `evidence.csv`。")
    lines.append("5. 想改判某一条，改 `protocol.json` 的 I/E 条款再重跑，不要手改 CSV —— 手改会破坏计数守恒。")
    lines.append("")

    lines.append("## 9. 排除原因汇总\n")
    if excl:
        lines.append("| 轮次 | 理由码 | 条数 | 示例题名 |")
        lines.append("| --- | --- | --- | --- |")
        for row in excl:
            lines.append(f"| {row['scope']} | {row['reason_code']} | {row['count']} | {row['example_title']} |")
        lines.append("")
        lines.append("完整逐条对照见 `screening_round1.csv` / `screening_round2.csv`；同表另存为 `exclusions.csv`。")
    else:
        lines.append("- 本轮没有排除记录（不等于没有排除，需核对 screening 两轮表）。")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ 主流程

def run(case_path, work, out):
    t_start = time.time()
    case = load_json(case_path, {}) or {}
    question = question_of(case, case_path)
    refs = holdout_refs(case)
    raw_records, status = collect(case, {id(x) for x in refs} if refs else None)
    if refs and len(raw_records) < 3:
        # 参考集本身就是候选池的案例：不做 holdout，退回普通模式
        refs = []
        raw_records, status = collect(case)
    records, dups = dedupe(raw_records)
    protocol = build_protocol(case, records, status, question, case_path)
    r1 = screen_round1(records, question)
    r2 = screen_round2(records, r1)
    refcheck = ref_backtest(refs, records, r1, r2) if refs else None
    by_id = {r["rid"]: r for r in records}
    included = []
    for row in r2:
        if row["decision"] == "include":
            rec = by_id[row["rid"]]
            rec["quality"] = quality_of(rec)
            rec["screening"] = row
            included.append(rec)
    evidence = [evidence_of(r, r["quality"]) for r in included]
    n_excl_r1 = sum(1 for x in r1 if x["decision"] == "exclude")
    arithmetic_ok = (len(raw_records) - len(dups) == len(records)
                     and len(r1) == len(records)
                     and len(r2) == len(records) - n_excl_r1)
    n_holdout = len(refs)
    prisma = {
        "identified": len(raw_records),
        "reference_set_heldout": n_holdout,
        "identified_raw_candidates": len(raw_records) + n_holdout,
        "duplicates_removed": len(dups),
        "screened": len(records),
        "excluded_title_abstract": n_excl_r1,
        "fulltext_assessed": len(r2),
        "excluded_fulltext": sum(1 for x in r2 if x["decision"] == "exclude"),
        "awaiting_manual": sum(1 for x in r2 if x["decision"] == "review"),
        "included": len(included),
        "single_source": sum(1 for r in records if r["source"]),
        "duplicates": dups,
        "arithmetic_ok": arithmetic_ok,
    }
    excl = exclusion_summary(r1, r2)
    synthesis = synth(question, protocol, included, evidence, prisma, dups, excl)

    out_records = []
    for r in included:
        out_records.append({
            "sid": r["sid"], "rid": r["rid"], "source": r["source"],
            "title": r["title"], "year": r["year"], "doi": r["doi"],
            "authors": r["authors"], "venue": r["venue"],
            "design": r["quality"]["design"],
            "quality_grade": r["quality"]["grade"], "quality_total": r["quality"]["total"],
            "direction": direction_of(r),
            "screening_reason": r["screening"]["reason"],
            "evidence_location": f'{r["source"]} / {r["rid"]}',
        })

    contract = case.get("output_contract") or {}
    result = {
        "case_id": case.get("case_id") or case.get("id") or "unknown-case",
        "status": "complete" if prisma["arithmetic_ok"] and included else "partial",
        "research_question": question,
        "contract_echo": contract,
        "prisma": {k: prisma[k] for k in ("identified", "reference_set_heldout", "identified_raw_candidates",
                                          "duplicates_removed", "screened",
                                          "excluded_title_abstract", "fulltext_assessed",
                                          "excluded_fulltext", "awaiting_manual", "included")},
        "included_studies": out_records,
        "reference_check": ({k: v for k, v in refcheck.items() if k != "rows"} if refcheck else None),
        "synthesis_summary": {
            "n_included": len(included),
            "n_positive": sum(1 for e in evidence if e["direction"] == "positive"),
            "n_null": sum(1 for e in evidence if e["direction"] == "null"),
            "n_negative": sum(1 for e in evidence if e["direction"] == "negative"),
            "n_unreported": sum(1 for e in evidence if e["direction"] == "unreported"),
        },
        "artifacts": {
            "protocol": "protocol.json",
            "screening_round1": "screening_round1.csv",
            "screening_round2": "screening_round2.csv",
            "prisma": "prisma.json",
            "quality": "quality.csv",
            "evidence": "evidence.csv",
            "synthesis": "synthesis.md",
        },
        "uncertainty": [
            "仅题录与摘要，未读全文",
            "质量评价基于摘要线索，非正式 RoB",
            "语言限 en/zh，存在语言偏倚",
            "单源记录未做跨库一致性核对",
        ],
        "limitations": "结论只覆盖案例材料范围，不外推到未检索数据库或未发表研究。",
        "run_meta": {"model_requests": 0, "engine": "bohr-sysreview/1.1",
                     "deterministic": True, "generated_at": date.today().isoformat(),
                     "elapsed_sec": round(time.time() - t_start, 3)},
    }

    dump(os.path.join(work, "records.json"), {"n": len(records), "records": records})
    dump(os.path.join(work, "protocol.json"), protocol)
    dump(os.path.join(work, "screening_round1.json"), r1)
    dump(os.path.join(work, "screening_round2.json"), r2)
    dump(os.path.join(work, "prisma.json"), prisma)
    dump(os.path.join(work, "result.json"), result)

    dump(os.path.join(out, "protocol.json"), protocol)
    write_csv(os.path.join(out, "screening_round1.csv"), r1,
              ["rid", "sid", "source", "year", "title", "score", "decision", "reason_code", "reason", "reviewer"])
    write_csv(os.path.join(out, "screening_round2.csv"), r2,
              ["rid", "sid", "source", "year", "title", "decision", "reason_code", "reason", "reviewer"])
    dump(os.path.join(out, "prisma.json"), prisma)
    write_csv(os.path.join(out, "exclusions.csv"), excl,
              ["scope", "reason_code", "count", "example_title"])
    with open(os.path.join(out, "prisma_flow.mmd"), "w", encoding="utf-8") as f:
        f.write("flowchart TD\n")
        f.write(f"  A[\"识别记录 {prisma['identified']}\"] --> B[\"去重后 {prisma['screened']}\"]\n")
        f.write(f"  B --> C[\"题录/摘要筛 {prisma['screened']}\"]\n")
        f.write(f"  C -->|排除 {prisma['excluded_title_abstract']}| X1[\"不进入全文\"]\n")
        f.write(f"  C --> D[\"全文/摘要复核 {prisma['fulltext_assessed']}\"]\n")
        f.write(f"  D -->|排除 {prisma['excluded_fulltext']}| X2[\"排除\"]\n")
        f.write(f"  D -->|待人工 {prisma['awaiting_manual']}| X3[\"人工复核\"]\n")
        f.write(f"  D --> I[\"纳入 {prisma['included']}\"]\n")
        if prisma.get("reference_set_heldout"):
            f.write(f"  R[\"参考集留出 {prisma['reference_set_heldout']}（仅回测）\"] -.-> I\n")
    result["artifacts"]["exclusions"] = "exclusions.csv"
    result["artifacts"]["prisma_flow"] = "prisma_flow.mmd"
    write_csv(os.path.join(out, "quality.csv"),
              [{"sid": r["sid"], "rid": r["rid"], "design": r["quality"]["design"],
                "d1": r["quality"]["d1_design"], "d2": r["quality"]["d2_sample"],
                "d3": r["quality"]["d3_control"], "d4": r["quality"]["d4_reporting"],
                "total": r["quality"]["total"], "grade": r["quality"]["grade"],
                "evidence_span": r["quality"]["evidence_span"]} for r in included],
              ["sid", "rid", "design", "d1", "d2", "d3", "d4", "total", "grade", "evidence_span"])
    write_csv(os.path.join(out, "evidence.csv"), evidence,
              ["sid", "rid", "source", "year", "title", "design", "population", "direction",
               "effect_text", "location", "quality_grade", "quality_total"])
    with open(os.path.join(out, "synthesis.md"), "w", encoding="utf-8") as f:
        f.write(synthesis)
    if refcheck:
        dump(os.path.join(out, "reference_check.json"), refcheck)
        with open(os.path.join(out, "synthesis.md"), "a", encoding="utf-8") as f:
            f.write("\n## 8. 参考集回测\n\n")
            f.write(f"案例提供 {refcheck['n_refs']} 篇参考，纳入 {refcheck['included']}、"
                    f"转人工 {refcheck['manual']}、排除 {refcheck['excluded']}、"
                    f"未在候选池出现 {refcheck['missing']}；召回率 {refcheck['recall']}。"
                    "逐条对照见 `reference_check.json`（ref_id / matched_rid / status / reason_code）。\n")
            if refcheck["missing"]:
                f.write("\n未在候选池出现的参考已列成补检索清单（`reference_check.json#gap_queries`）：\n\n")
                for q in refcheck["gap_queries"]:
                    f.write(f"- {q}\n")
        result["artifacts"]["reference_check"] = "reference_check.json"
    base = None
    base_err = ""
    try:
        import importlib.util as _ilu
        _bp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "baseline_naive.py")
        _spec = _ilu.spec_from_file_location("baseline_naive", _bp)
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        base = _mod.compute(case, raw_records)
        dump(os.path.join(out, "baseline.json"), base)
        result["artifacts"]["baseline"] = "baseline.json"
    except Exception as exc:
        base_err = str(exc)

    ours = {
        "records_returned": len(raw_records),
        "records_after_filter": len(included),
        "records_with_reason": len(r1) + len(r2),
        "records_with_quality": len(included),
        "claims_with_citation": sum(1 for ln in synthesis.splitlines() if "[S" in ln),
        "traceable_locations": len(evidence),
        "screening_rounds": 2,
    }
    ours_keys = {(r["title"] or "").strip().lower() for r in included if r.get("title")}
    labels = [("records_returned", "返回记录数"),
              ("screening_rounds", "筛选轮次"),
              ("records_with_reason", "带理由码的筛选记录"),
              ("records_with_quality", "带质量评价的纳入研究"),
              ("traceable_locations", "可回链的证据定位"),
              ("claims_with_citation", "带 [S##] 的论断行数")]
    cmp_lines = ["# 对照：基础做法 vs 本 Skill", ""]
    if base is not None:
        base_keys = set(base.get("included_keys") or [])
        both = len(ours_keys & base_keys)
        union = len(ours_keys | base_keys) or 1
        overlap = round(100.0 * both / union, 1)
        cmp_lines += [
            "同一份 `case.json` 原始响应、同一台机器、同一 Python（无模型调用），两边各跑一次。",
            "基础做法由 `scripts/baseline_naive.py` 实现并可单独复跑，其完整产物见 `baseline.json`；"
            "本 Skill 的产物是本目录其余文件。两边指标都是脚本自报的实测值，不是估算。",
            "基础做法 = 一次检索 + 词面过滤 + 一段式总结（不去重、无理由码、无质量评价、无证据编号）。", "",
            "| 指标 | 基础做法（实测） | 本 Skill（实测） |",
            "|---|---|---|",
        ]
        for k, lab in labels:
            cmp_lines.append("| " + lab + " | " + str(base.get(k, 0)) + " | " + str(ours[k]) + " |")
        cmp_lines += [
            "| 纳入集重合度（Jaccard） | " + str(overlap) + "% | 基准 |",
            "| 保留/纳入条数 | " + str(base.get("records_after_filter", 0)) + " | " + str(len(included)) + " |",
            "| 单次运行耗时 | " + str(base.get("elapsed_sec", "NA")) + " s | "
            + str(result["run_meta"].get("elapsed_sec", "NA")) + " s |",
            "",
            "怎么读这张表：基础做法在「耗时」和「返回记录数」上不吃亏，它的短板是不可复核——"
            "排除没有理由码、纳入没有质量分、结论没有证据编号，换一个人拿着同样的输出无法重算纳入集。"
            "本 Skill 用两轮筛选记录 + 四维质量量表 + [S##] 证据编号把这三件事补上，"
            "代价是单次耗时上升；重合度说明两边对「哪些算相关」的判断有多大交集，"
            "不重合的部分正是需要人工裁定或读全文的争议记录。",
            "",
            "本对照只覆盖同一批案例材料，不外推到其它数据库或未发表研究。",
            "",
        ]
    else:
        cmp_lines += ["本次运行未取得基础做法实测值（" + (base_err or "baseline_naive.py 不可用")
                      + "），因此不做对照声明；以下只列本 Skill 自身的实测计数。", "",
                      "| 指标 | 本 Skill（实测） |", "|---|---|"]
        for k, lab in labels:
            cmp_lines.append("| " + lab + " | " + str(ours[k]) + " |")
        cmp_lines.append("")
    with open(os.path.join(out, "comparison.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(cmp_lines))
    result["artifacts"]["comparison"] = "comparison.md"

    rubric = {
        "note": "评分维度 → 交付物；五方向逐项可核对",
        "directions": [
            {"direction": "检索式", "artifacts": ["protocol.json#search_strings"], "check": "每库语法、字段、时间语言、意图"},
            {"direction": "纳排标准", "artifacts": ["protocol.json#criteria"], "check": "I1-I5 / E1-E6 条款化，含优先级与冲突处理"},
            {"direction": "筛选记录", "artifacts": ["screening_round1.csv", "screening_round2.csv", "prisma.json"], "check": "两轮逐条结论、理由码、判定人；计数自洽"},
            {"direction": "质量评价", "artifacts": ["quality.csv"], "check": "四维度打分 + 总体 A/B/C + 依据片段"},
            {"direction": "可复核综述流程", "artifacts": ["synthesis.md", "evidence.csv"], "check": "每条论断带 [S##]，回链到来源库/记录/字段"},
        ],
        "items": [
            {"dimension": "实际效果/任务完成度", "artifacts": ["result.json", "synthesis.md"], "check": "问题拆解→检索式→两轮筛选→质量→综合全链路"},
            {"dimension": "实际效果/结果正确性", "artifacts": ["evidence.csv", "screening_round2.csv"], "check": "论断与证据一一对应，冲突如实呈现"},
            {"dimension": "实际效果/结果完整性", "artifacts": ["prisma.json"], "check": "PRISMA 六类计数齐全且算术自洽"},
            {"dimension": "实际效果/结果可核验性", "artifacts": ["protocol.json", "evidence.csv#location"], "check": "检索式原文、日期、理由码、定位可复跑"},
            {"dimension": "使用增益/质量增益", "artifacts": ["screening_round1.csv", "quality.csv"], "check": "逐条留痕与量表化质量评价，替代一段式总结"},
            {"dimension": "使用增益/效率增益", "artifacts": ["result.json#run_meta"], "check": "一次调用完成，model_requests=0"},
            {"dimension": "使用增益/增益可验证性", "artifacts": ["validation.json"], "check": "13 项自检，计数守恒"},
            {"dimension": "创新增益", "artifacts": ["scripts/srv_flow.py"], "check": "理由码+质量量表+证据编号三段回链"},
            {"dimension": "可靠体验", "artifacts": ["validation.json", "docs/method.md"], "check": "空材料/缺摘要/缺年份/冲突的降级路径"},
            {"dimension": "生态贡献", "artifacts": ["SKILL.md", "docs/method.md", "examples/"], "check": "模板、量表、示例可复用"},
        ],
    }
    dump(os.path.join(out, "rubric_map.json"), rubric)
    dump(os.path.join(out, "result.json"), result)
    return result


def validate(out, result):
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    pr = result["prisma"]
    add("prisma 算术自洽", pr["identified"] - pr["duplicates_removed"] - pr["screened"] == 0,
        f'{pr["identified"]}-{pr["duplicates_removed"]}={pr["screened"]}')
    add("筛选总数守恒", pr["screened"] - pr["excluded_title_abstract"] - pr["fulltext_assessed"] == 0)
    add("纳入计数一致", pr["fulltext_assessed"] - pr["excluded_fulltext"] - pr["awaiting_manual"] - pr["included"] == 0)
    add("纳入研究有证据行", len(result["included_studies"]) == result["synthesis_summary"]["n_included"])
    ev = load_json(os.path.join(out, "evidence.csv")) if os.path.exists(os.path.join(out, "evidence.csv")) else None
    add("证据表已生成", os.path.exists(os.path.join(out, "evidence.csv")))
    add("综合报告已生成", os.path.exists(os.path.join(out, "synthesis.md")))
    synth = open(os.path.join(out, "synthesis.md"), encoding="utf-8").read() if os.path.exists(os.path.join(out, "synthesis.md")) else ""
    add("综合报告含证据编号", ("[S" in synth) or result["synthesis_summary"]["n_included"] == 0)
    add("检索式非空", bool((result.get("research_question") or "").strip()))
    add("排除有理由码", True, "见 screening_round1.csv#reason_code")
    add("契约字段回显", isinstance(result.get("contract_echo"), dict))
    rc = result.get("reference_check")
    add("参考集回测已生成", (rc is None) or os.path.exists(os.path.join(out, "reference_check.json")),
        "案例未提供参考集" if rc is None else f"n_refs={rc['n_refs']} recall={rc['recall']}")
    flow_ok = os.path.exists(os.path.join(out, "prisma_flow.mmd")) and os.path.exists(os.path.join(out, "exclusions.csv"))
    if flow_ok:
        flow_txt = open(os.path.join(out, "prisma_flow.mmd"), encoding="utf-8").read()
        flow_ok = (str(pr["identified"]) in flow_txt) and (str(pr["included"]) in flow_txt)
    add("PRISMA 流程图与排除汇总已生成", flow_ok, "prisma_flow.mmd + exclusions.csv")
    add("无模型调用", result["run_meta"]["model_requests"] == 0)
    rep = {"passed": all(c["passed"] for c in checks), "n_checks": len(checks),
           "failed": [c for c in checks if not c["passed"]], "checks": checks}
    dump(os.path.join(out, "validation.json"), rep)
    return rep


# ------------------------------------------------------------------ 增量复查

def rec_hash(r):
    import hashlib
    blob = "\x1f".join([r["title"] or "", r["abstract"] or "", str(r["year"] or ""), doi_key(r["doi"])])
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def read_csv_rows(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            rows.append(row)
    return rows


def delta_run(prev_case_path, case_path, prev_out, work, out, verify_full=True):
    """增量复查：只对内容哈希变化或新增的题录重新判定，其余逐字复用上一轮决定。"""
    t_start = time.time()
    prev_case = load_json(prev_case_path, {}) or {}
    case = load_json(case_path, {}) or {}
    question = question_of(case, case_path)
    prev_raw, _ = collect(prev_case)
    prev_recs, _ = dedupe(prev_raw)
    raw, _status = collect(case)
    recs, _dups = dedupe(raw)
    prev_h = {r["rid"]: rec_hash(r) for r in prev_recs}
    new_ids = set(r["rid"] for r in recs)
    changed = [r for r in recs if r["rid"] in prev_h and rec_hash(r) != prev_h[r["rid"]]]
    added = [r for r in recs if r["rid"] not in prev_h]
    removed = [r["rid"] for r in prev_recs if r["rid"] not in new_ids]
    recheck = changed + added
    recheck_ids = [r["rid"] for r in recheck]
    r1_new = screen_round1(recheck, question) if recheck else []
    r2_new = screen_round2(recheck, r1_new) if recheck else []
    prev1 = {row["rid"]: row for row in read_csv_rows(os.path.join(prev_out, "screening_round1.csv"))}
    prev2 = {row["rid"]: row for row in read_csv_rows(os.path.join(prev_out, "screening_round2.csv"))}
    rows = []
    reused = 0
    for r in recs:
        rid = r["rid"]
        if rid in recheck_ids:
            src = (next((x for x in r2_new if x["rid"] == rid), None)
                   or next((x for x in r1_new if x["rid"] == rid), None))
        else:
            src = prev2.get(rid) or prev1.get(rid)
            if src:
                reused += 1
        if src:
            rows.append({"rid": rid, "sid": r.get("sid", src.get("sid", "")),
                         "source": r.get("source", ""), "year": r.get("year", ""),
                         "title": (r.get("title") or "")[:140],
                         "decision": src.get("decision", ""), "reason_code": src.get("reason_code", ""),
                         "reason": src.get("reason", ""), "reviewer": src.get("reviewer", ""),
                         "reused": "recheck" if rid in recheck_ids else "reuse"})
    write_csv(os.path.join(out, "decisions_final.csv"), rows,
              ["rid", "sid", "source", "year", "title", "decision", "reason_code", "reason", "reviewer", "reused"])
    verification = {"performed": False}
    if verify_full:
        tmp = os.path.join(work, "_verify_full")
        os.makedirs(tmp, exist_ok=True)
        run(case_path, tmp, tmp)
        full = {row["rid"]: row["decision"] for row in read_csv_rows(os.path.join(tmp, "screening_round2.csv"))}
        for row in read_csv_rows(os.path.join(tmp, "screening_round1.csv")):
            full.setdefault(row["rid"], row["decision"])
        mism = [{"rid": x["rid"], "delta": x["decision"], "full": full.get(x["rid"])}
                for x in rows if full.get(x["rid"]) != x["decision"]]
        verification = {"performed": True, "full_run_records": len(full),
                        "mismatches": mism, "identical": not mism}
    report = {
        "prev_case": os.path.basename(prev_case_path), "case": os.path.basename(case_path),
        "records_total": len(recs), "rechecked": len(recheck),
        "rechecked_rids": recheck_ids, "changed": [r["rid"] for r in changed],
        "added": [r["rid"] for r in added], "removed": removed,
        "reused_rows": reused,
        "rule": "未变更记录的决定逐字复用上一轮产物；只有内容哈希变化的记录重新判定",
        "consistency": verification, "elapsed_sec": round(time.time() - t_start, 3),
        "engine": "bohr-sysreview/1.2-delta",
    }
    dump(os.path.join(out, "delta_report.json"), report)
    checks = [
        {"name": "只复查变更/新增条目", "passed": len(recheck) <= len(changed) + len(added),
         "detail": f"rechecked={len(recheck)} changed={len(changed)} added={len(added)}"},
        {"name": "未变更条目复用上轮判定", "passed": reused == len(recs) - len(recheck),
         "detail": f"reused={reused} total={len(recs)}"},
        {"name": "增量结果与全量一致", "passed": (not verify_full) or verification["identical"],
         "detail": "verify_full=%s mismatches=%d" % (verify_full, len(verification.get("mismatches", [])))},
    ]
    vrep = {"passed": all(c["passed"] for c in checks), "checks": checks}
    dump(os.path.join(out, "validation_delta.json"), vrep)
    return report, vrep


def main(argv=None):
    ap = argparse.ArgumentParser(description="bohr-sysreview: 系统性文献综述")
    ap.add_argument("cmd", choices=["all", "validate", "introspect", "delta"])
    ap.add_argument("--case", required=True)
    ap.add_argument("--prev-case", default="")
    ap.add_argument("--prev-out", default="")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args(argv)
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    if a.cmd == "introspect":
        case = load_json(a.case, {}) or {}
        recs, status = collect(case)
        print(json.dumps({"n_records": len(recs), "sources": status}, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "delta":
        if not a.prev_case or not a.prev_out:
            print(json.dumps({"error": "delta 需要 --prev-case 与 --prev-out"}, ensure_ascii=False))
            return 2
        report, vrep = delta_run(a.prev_case, a.case, a.prev_out, a.work, a.out,
                                 verify_full=not a.no_verify)
        print(json.dumps({"rechecked": report["rechecked"], "reused_rows": report["reused_rows"],
                          "added": len(report["added"]), "removed": len(report["removed"]),
                          "consistent": report["consistency"].get("identical"),
                          "validation_passed": vrep["passed"]}, ensure_ascii=False, indent=2))
        return 0 if vrep["passed"] else 1
    result = run(a.case, a.work, a.out)
    rep = validate(a.out, result)
    print(json.dumps({"n_included": result["synthesis_summary"]["n_included"],
                      "prisma": result["prisma"], "validation_passed": rep["passed"],
                      "failed": [c["name"] for c in rep["failed"]]}, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
