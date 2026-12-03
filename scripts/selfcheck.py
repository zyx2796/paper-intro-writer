#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""14-gate deterministic self-checker for Introduction & Related Work deliverables (v2.0).

Upgrades in v2.0:
  - Enforces contextual semantic number binding (`zero_unverified_numbers`).
  - Closes `needs_confirm` bypass (`source_quotes_verified` + `needs_confirm_governance`).
  - Enforces 4 explicit section headings in `manuscript.md` (`four_sections_rendered`).
  - Enforces referential integrity on `gap_derivation_chain` (`pillar3_gap_derived`).
  - Enforces structured bibliography metadata (`reference_metadata_structured`).
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List


def run_selfcheck(work_dir: Path, out_dir: Path) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def record(name: str, level: str, passed: bool, detail: str, fix_hint: str = "") -> None:
        checks.append({
            "check": name,
            "severity": "pass" if passed else level,
            "passed": passed,
            "detail": detail,
            "fix_hint": "" if passed else fix_hint,
        })

    res_path = out_dir / "result.json"
    if not res_path.exists():
        record("result_json_exists", "fail", False, "output/result.json does not exist.", "Run `run_pipeline.py finalize`.")
        report = {"passed": False, "fail_count": 1, "warn_count": 0, "checks": checks}
        (out_dir / "selfcheck.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    res = json.loads(res_path.read_text(encoding="utf-8-sig"))
    status = res.get("status")
    has_case_id = bool(res.get("case_id"))
    valid_status = status in ("complete", "partial", "unable")
    record(
        "result_json_schema",
        "fail",
        has_case_id and valid_status and bool(res.get("status_reason")),
        f"case_id={res.get('case_id')!r}, status={status!r}",
        "Ensure case_id, valid status (complete|partial|unable), and status_reason are present.",
    )

    if status == "unable":
        sources = res.get("sources") or []
        content_files = [s for s in sources if s.get("role") not in ("case_spec", "task_brief") and int(s.get("extracted_chars") or 0) > 0]
        justified = len(content_files) == 0
        record(
            "unable_justified",
            "fail",
            justified,
            f"status='unable' with {len(content_files)} readable content file(s).",
            "Readable input files exist; populate work/writing_plan.json and re-run finalize.",
        )
        fail_n = sum(1 for c in checks if c["severity"] == "fail")
        warn_n = sum(1 for c in checks if c["severity"] == "warn")
        report = {"case_id": res.get("case_id"), "passed": fail_n == 0, "fail_count": fail_n, "warn_count": warn_n, "checks": checks}
        (out_dir / "selfcheck.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    # Gate 2: output_contract completeness
    missing_ck = (res.get("contract_coverage") or {}).get("missing") or []
    record(
        "output_contract_complete",
        "fail",
        len(missing_ck) == 0,
        f"Missing contract keys: {missing_ck}",
        "Fill missing keys in writing_plan.json -> contract_answers.",
    )

    # Gate 3: Editable artifacts + explicit 4-section headings in manuscript.md (P1-4)
    md_path = out_dir / "manuscript.md"
    md_ok = md_path.exists() and md_path.stat().st_size > 120
    matrix_ok = (out_dir / "evidence_and_comparison_matrix.md").exists()
    qm = res.get("quality_metrics") or {}
    four_headings_ok = bool(qm.get("four_headings_in_manuscript_md"))
    record(
        "editable_artifacts_and_four_headings",
        "fail",
        md_ok and matrix_ok and four_headings_ok,
        f"manuscript.md_ok={md_ok}, matrix_ok={matrix_ok}, four_headings_visible={four_headings_ok}",
        "Ensure finalize rendered all four section headings (Background, Related Work, Research Gap, Contributions) into manuscript.md.",
    )

    secs = res.get("sections") or {}

    # Gate 4: Pillar 1 — Research Background ("立得住")
    bg = secs.get("research_background") or {}
    bg_prose = str(bg.get("prose") or "").strip()
    cliche_n = int(qm.get("cliche_hit_count") or 0)
    record(
        "pillar1_background_grounded",
        "fail" if (len(bg_prose) < 60 or cliche_n > 0) else "pass",
        len(bg_prose) >= 60 and cliche_n == 0,
        f"background_chars={len(bg_prose)}, cliche_hits={cliche_n}",
        "Ensure non-empty research background (>=60 chars) and eliminate cliché openings.",
    )

    # Gate 5: Pillar 2 — Related Work Grouped Comparison & Anti-Laundry-List ("分得清", P1-1)
    rw = secs.get("related_work") or {}
    rw_prose = str(rw.get("prose") or "").strip()
    pool_total = int((res.get("citation_coverage") or {}).get("pool_total") or 0)
    group_n = int(qm.get("thematic_group_count") or 0)
    dim_n = int(qm.get("comparison_dimension_count") or 0)
    laundry = bool(qm.get("laundry_list_detected"))
    need_groups = 2 if pool_total >= 2 else (1 if pool_total == 1 else 0)
    record(
        "pillar2_related_work_grouped",
        "fail",
        len(rw_prose) >= 80 and group_n >= need_groups and dim_n >= 2 and not laundry,
        f"rw_chars={len(rw_prose)}, groups={group_n} (need>={need_groups}), dims={dim_n}, laundry_list={laundry} {qm.get('laundry_list_reasons', [])}",
        "Organize related work into >=2 thematic routes with explicit comparison connectors instead of 3+ consecutive single-paper summary sentences.",
    )

    # Gate 6: Pillar 3 — Research Gap Referential Integrity ("说得实", P1-2)
    gaps = res.get("gap_derivation_chain") or []
    gap_prose = str((secs.get("research_gap") or {}).get("prose") or "").strip()
    dangling_n = int(qm.get("dangling_gap_ref_count") or 0)
    gaps_valid = (
        len(gaps) >= 1
        and dangling_n == 0
        and all(
            bool(g.get("unresolved_bottleneck"))
            and bool(g.get("how_this_work_fills_gap"))
            and bool(g.get("referential_integrity_ok", True))
            and (
                bool(g.get("derived_from_cite_keys"))
                or bool(g.get("derived_from_groups"))
                or g.get("basis_type") in ("author_judgment", "needs_confirm")
            )
            for g in gaps
        )
    )
    record(
        "pillar3_gap_derived",
        "fail",
        len(gap_prose) >= 40 and gaps_valid,
        f"gap_chars={len(gap_prose)}, structured_gaps={len(gaps)}, dangling_refs={dangling_n}, valid_links={gaps_valid}",
        "Every gap must point to existing group_ids in related_work.groups and cited keys actually discussed in related work.",
    )

    # Gate 7: Pillar 4 — Contributions Aligned to Internal Evidence ("对得上")
    contribs = res.get("contribution_alignment") or []
    con_prose = str((secs.get("contributions") or {}).get("prose") or "").strip()
    contribs_valid = len(contribs) >= 1 and all(
        bool(c.get("statement")) and bool(c.get("internal_evidence_anchor")) and bool(c.get("scope_boundary"))
        for c in contribs
    )
    record(
        "pillar4_contributions_aligned",
        "fail",
        len(con_prose) >= 40 and contribs_valid,
        f"contrib_chars={len(con_prose)}, items={len(contribs)}, anchored_with_scope={contribs_valid}",
        "Ensure every contribution item specifies internal_evidence_anchor (section/figure/table) and scope_boundary.",
    )

    # Gate 8: Zero Ghost Citations
    ghosts = (res.get("citation_coverage") or {}).get("ghost_citations") or []
    record(
        "zero_ghost_citations",
        "fail",
        len(ghosts) == 0,
        f"Ghost citations outside input pool: {ghosts}",
        "Remove or replace any cite_key not present in work/citation_pool.json; use [CITATION_NEEDED: ...] + human_confirm if pool lacks coverage.",
    )

    # Gate 9: Contextual Semantic Number Grounding (P0-1)
    unv_nums = res.get("unverified_numbers") or []
    record(
        "zero_unverified_numbers",
        "fail",
        len(unv_nums) == 0,
        f"unverified_numbers={unv_nums}",
        "Every quantitative number (especially multipliers like 3x/3倍 and percentages) must co-occur with its entity/metric in a verified source sentence.",
    )

    # Gate 10: Verbatim Source Quote Verification & Anti-Bypass (P0-2)
    bad_quotes: List[str] = []
    bad_statuses = {"unverified", "unjustified_needs_confirm", "missing_quote", "too_short"}
    for gw in res.get("related_work_matrix") or []:
        if gw.get("quote_verification") in bad_statuses:
            bad_quotes.append(f"rw:{gw.get('cite_key')}({gw.get('quote_verification')})")
    for cl in res.get("claims_evidence_map") or []:
        if cl.get("quote_verification") in bad_statuses:
            bad_quotes.append(f"claim:{cl.get('claim_id')}({cl.get('quote_verification')})")
    for vc in contribs:
        if vc.get("quote_verification") in bad_statuses:
            bad_quotes.append(f"contrib:{vc.get('contrib_id')}({vc.get('quote_verification')})")
    record(
        "source_quotes_verified",
        "fail",
        len(bad_quotes) == 0,
        f"Invalid/unverified quotes: {bad_quotes}",
        "Provide genuine verbatim substrings from extracted source texts; non-empty fake quotes are never exempted by needs_confirm.",
    )

    # Gate 11: needs_confirm Governance & Ratio Cap (P0-2)
    nc_count = int(qm.get("needs_confirm_count") or 0)
    nc_ratio = float(qm.get("needs_confirm_ratio") or 0.0)
    hc_list = res.get("human_confirm") or []
    nc_logged_ok = (nc_count == 0) or any("NEEDS_CONFIRM" in str(x) for x in hc_list)
    record(
        "needs_confirm_governance",
        "fail",
        nc_ratio <= 0.30 and nc_logged_ok,
        f"needs_confirm_count={nc_count}, ratio={nc_ratio:.2f} (cap<=0.30), logged_in_human_confirm={nc_logged_ok}",
        "Keep metadata-only empty-quote needs_confirm <=30% of items and ensure every item is recorded in human_confirm.",
    )

    # Gate 12: Structured Reference Metadata Quality (P1-3)
    malformed_refs = (res.get("citation_coverage") or {}).get("malformed_reference_keys") or []
    refs_list = res.get("references") or []
    missing_venue_cnt = sum(1 for r in refs_list if not str(r.get("venue") or "").strip())
    record(
        "reference_metadata_structured",
        "fail" if len(malformed_refs) > 0 else ("warn" if missing_venue_cnt > 0 and len(refs_list) > 0 else "pass"),
        len(malformed_refs) == 0 and (missing_venue_cnt == 0 or len(refs_list) == 0),
        f"malformed_titles={malformed_refs}, missing_venue_count={missing_venue_cnt}/{len(refs_list)}",
        "Ensure author, title, venue/journal, and year are cleanly separated without raw citation strings stuffed into title.",
    )

    # Gate 13: Draft Revision Change Log Check
    sources = res.get("sources") or []
    has_existing_draft = any(s.get("role") == "existing_draft" for s in sources)
    changes = res.get("change_records") or []
    record(
        "revision_change_records",
        "warn",
        (not has_existing_draft) or len(changes) >= 1,
        f"has_existing_draft={has_existing_draft}, change_records_count={len(changes)}",
        "When revising an existing draft, populate change_records with before/after/reason entries.",
    )

    # Gate 14: Credential / Token Leak Scan
    leaked = False
    for f in out_dir.glob("*"):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".tex", ".bib", ".txt"):
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"\basp_[0-9a-f]{24,}\b", txt):
                leaked = True
                break
    record(
        "no_credential_leak",
        "fail",
        not leaked,
        f"credential_leaked={leaked}",
        "Never include API tokens in output artifacts.",
    )

    fail_count = sum(1 for c in checks if c["severity"] == "fail")
    warn_count = sum(1 for c in checks if c["severity"] == "warn")
    report = {
        "schema_version": "intro-related-work-selfcheck/2.0",
        "case_id": res.get("case_id"),
        "result_status": status,
        "passed": fail_count == 0,
        "fail_count": fail_count,
        "warn_count": warn_count,
        "checks": checks,
        "manual_review_reminders": [
            "Verify that thematic grouping reflects genuine methodological trade-offs rather than superficial keyword clustering.",
            "When grounding_scope=='secondary_target_manuscript', quotes verify consistency with the target manuscript's citation context rather than primary cited PDFs.",
            "Check all items listed in result.json -> human_confirm before final journal submission.",
        ],
    }
    (out_dir / "selfcheck.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Run 14-gate verification selfcheck on compiled output.")
    ap.add_argument("--work", type=Path, default=Path("/app/work"))
    ap.add_argument("--out", type=Path, default=Path("/app/output"))
    args = ap.parse_args()
    rep = run_selfcheck(args.work, args.out)
    print(json.dumps({
        "stage": "selfcheck",
        "case_id": rep.get("case_id"),
        "passed": rep["passed"],
        "fail_count": rep["fail_count"],
        "warn_count": rep["warn_count"],
        "failed_checks": [
            {"check": c["check"], "detail": c["detail"], "fix_hint": c["fix_hint"]}
            for c in rep["checks"] if c["severity"] == "fail"
        ],
    }, ensure_ascii=False))
    return 0 if rep["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
