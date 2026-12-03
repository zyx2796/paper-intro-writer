#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Programmatic A/B evaluator comparing Baseline Markdown vs With-Skill output on identical input.

Computes objective, reproducible metrics on both arms:
  - four_explicit_sections_score (0..4): presence of Background, Related Work, Research Gap, Contributions headings
  - cliche_hit_count: matches against ZH/EN cliché blacklist
  - laundry_list_detected: 3+ consecutive flat single-paper summary sentences
  - unverified_number_count: quantitative numbers failing contextual sentence grounding against fact_pool
  - structured_reference_quality: fraction of references with separated author / title / venue / year
  - traceability_artifacts: presence of verifiable comparison matrix, gap chain, contribution anchors, selfcheck
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from ingest_materials import CLICHE_PATTERNS_EN, CLICHE_PATTERNS_ZH, detect_laundry_list
from verify_and_compile import build_verified_number_records, verify_prose_numbers_contextually


SECTION_PATTERNS = {
    "background": re.compile(r"#+\s*.*(?:研究背景|Research\s+Background)", re.I),
    "related_work": re.compile(r"#+\s*.*(?:相关工作|文献综述|Related\s+Works?|Literature\s+Review)", re.I),
    "research_gap": re.compile(r"#+\s*.*(?:研究空白|问题切入|Research\s+Gap|Motivation)", re.I),
    "contributions": re.compile(r"#+\s*.*(?:贡献|Contributions?)", re.I),
}


def grade_markdown(md_text: str, work_dir: Path, out_dir: Path = None) -> Dict[str, Any]:
    fact_pool = json.loads((work_dir / "fact_pool.json").read_text(encoding="utf-8-sig"))
    verified_records = build_verified_number_records(fact_pool, [])

    # Strip References & Appendix sections when auditing body numbers and clichés
    ref_split = re.split(r"\n#+\s*(?:参考文献|References|Bibliography|附录|Appendix)\b", md_text, maxsplit=1)
    body_text = ref_split[0]
    # Remove markdown heading lines before scanning quantitative prose numbers
    body_no_headings = re.sub(r"(?m)^\s*#+\s+.*$", "", body_text)
    ref_text = md_text[len(body_text):]

    sec_hits = {k: bool(pat.search(body_text)) for k, pat in SECTION_PATTERNS.items()}
    cliches: List[str] = []
    for pat in CLICHE_PATTERNS_ZH + CLICHE_PATTERNS_EN:
        for m in re.finditer(pat, body_no_headings, re.I):
            cliches.append(m.group(0))

    laundry, laundry_reasons = detect_laundry_list(body_no_headings)
    verified_nums, unverified_nums = verify_prose_numbers_contextually(body_no_headings, verified_records)

    ref_lines = [ln.strip() for ln in ref_text.splitlines() if re.match(r"^(?:\[\d+\]|\d+\.|-)\s+", ln.strip())]
    ordered_first_seen: List[int] = []
    for m in re.finditer(r"\[(\d+(?:\s*[-,–]\s*\d+)*)\]", body_no_headings):
        raw_inner = m.group(1)
        for rng in re.split(r"\s*,\s*", raw_inner):
            if "–" in rng or "-" in rng:
                ab_parts = re.split(r"\s*[–\-]\s*", rng)
                if len(ab_parts) == 2 and ab_parts[0].isdigit() and ab_parts[1].isdigit():
                    nums_here = list(range(int(ab_parts[0]), int(ab_parts[1]) + 1))
                else:
                    nums_here = [int(x) for x in re.findall(r"\d+", rng)]
            else:
                nums_here = [int(x) for x in re.findall(r"\d+", rng)]
            for n in nums_here:
                if n not in ordered_first_seen:
                    ordered_first_seen.append(n)

    # Check IEEE sequential numbering rule: kth newly introduced citation should equal k (no jumping to [28] before [19]!)
    out_of_order_jumps = sum(1 for idx, cnum in enumerate(ordered_first_seen, 1) if cnum != idx)
    in_text_nums = set(ordered_first_seen)
    dangling_in_text = sorted(n for n in in_text_nums if n > len(ref_lines) or n <= 0)

    has_result_json = bool(out_dir and (out_dir / "result.json").exists())
    has_matrix = bool(out_dir and (out_dir / "evidence_and_comparison_matrix.md").exists())
    has_selfcheck_pass = False
    if out_dir and (out_dir / "selfcheck.json").exists():
        sc = json.loads((out_dir / "selfcheck.json").read_text(encoding="utf-8-sig"))
        has_selfcheck_pass = bool(sc.get("passed"))

    return {
        "explicit_four_sections": sum(1 for v in sec_hits.values() if v),
        "section_flags": sec_hits,
        "cliche_hit_count": len(cliches),
        "cliches": cliches,
        "laundry_list_detected": laundry,
        "laundry_reasons": laundry_reasons,
        "contextual_numbers_verified": len(verified_nums),
        "unverified_number_count": len(unverified_nums),
        "unverified_numbers": unverified_nums,
        "in_text_citation_indices": len(in_text_nums),
        "reference_entries_listed": len(ref_lines),
        "citation_order_violations": out_of_order_jumps,
        "dangling_citation_indices": dangling_in_text,
        "has_contract_result_json": has_result_json,
        "has_audit_matrix": has_matrix,
        "has_selfcheck_passed": has_selfcheck_pass,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate Baseline vs With-Skill Markdown outputs on identical case.")
    ap.add_argument("--work", type=Path, required=True, help="Initialized work directory with fact_pool.json")
    ap.add_argument("--baseline-md", type=Path, required=True)
    ap.add_argument("--skill-out-dir", type=Path, required=True)
    ap.add_argument("--report-json", type=Path, required=True)
    args = ap.parse_args()

    base_md = args.baseline_md.read_text(encoding="utf-8-sig")
    skill_md = (args.skill_out_dir / "manuscript.md").read_text(encoding="utf-8-sig")

    base_metrics = grade_markdown(base_md, args.work, None)
    skill_metrics = grade_markdown(skill_md, args.work, args.skill_out_dir)

    comparison = {
        "baseline_no_skill": base_metrics,
        "with_skill_v2": skill_metrics,
        "delta": {
            "explicit_sections_gain": skill_metrics["explicit_four_sections"] - base_metrics["explicit_four_sections"],
            "cliche_reduction": base_metrics["cliche_hit_count"] - skill_metrics["cliche_hit_count"],
            "unverified_number_reduction": base_metrics["unverified_number_count"] - skill_metrics["unverified_number_count"],
            "citation_order_violation_reduction": base_metrics["citation_order_violations"] - skill_metrics["citation_order_violations"],
            "dangling_citation_reduction": len(base_metrics["dangling_citation_indices"]) - len(skill_metrics["dangling_citation_indices"]),
        },
    }
    args.report_json.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(comparison, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
