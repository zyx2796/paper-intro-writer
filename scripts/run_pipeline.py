#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified CLI entrypoint for intro-related-work-writer.

Subcommands:
  start     Scan /input, extract PDFs/DOCX/Bib/texts, build citation & fact pools,
            write work/brief.md + work/writing_plan.json + early partial output/result.json.
  inspect   Print excerpts from work/extracted_texts/ or filter work/citation_pool.json.
  finalize  Compile manuscript.md / manuscript.tex / references.bib / result.json /
            evidence_and_comparison_matrix.md and execute 12-gate selfcheck.py.
  selfcheck Re-run selfcheck.py standalone.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path

from ingest_materials import run_start
from selfcheck import run_selfcheck
from verify_and_compile import compile_deliverables


def run_inspect(work_dir: Path, file_filter: str, section_kw: str, max_chars: int, list_citations: bool) -> int:
    if list_citations:
        cp = work_dir / "citation_pool.json"
        if not cp.exists():
            print("citation_pool.json not found; run `start` first.")
            return 1
        items = json.loads(cp.read_text(encoding="utf-8"))
        for it in items:
            print(f"[{it['cite_key']}] ({it.get('year','')}) {it.get('authors_display','')} | {it.get('title','')} | tier={it.get('evidence_tier','')}")
            if it.get("summary_or_abstract"):
                print(f"    summary: {it['summary_or_abstract'][:260]}")
        return 0

    tdir = work_dir / "extracted_texts"
    if not tdir.exists():
        print("extracted_texts/ not found; run `start` first.")
        return 1

    files = sorted(tdir.glob("*.txt"))
    if file_filter:
        files = [f for f in files if file_filter.lower() in f.name.lower()]
    for f in files:
        txt = f.read_text(encoding="utf-8", errors="replace")
        print(f"=== {f.name} (total_chars={len(txt)}) ===")
        if section_kw:
            lines = txt.splitlines()
            hits = []
            for i, ln in enumerate(lines):
                if section_kw.lower() in ln.lower():
                    lo = max(0, i - 3)
                    hi = min(len(lines), i + 35)
                    hits.append("\n".join(lines[lo:hi]))
            out = "\n---\n".join(hits)[:max_chars]
            print(out if out else f"(keyword '{section_kw}' not found in {f.name})")
        else:
            print(txt[:max_chars])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="run_pipeline.py", description="Evidence-anchored Introduction & Related Work pipeline.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start", help="Scan input materials and bootstrap workspace + partial result.json")
    p_start.add_argument("--case", type=Path, default=Path("/input/case.json"))
    p_start.add_argument("--task", type=Path, default=Path("/input/task.md"))
    p_start.add_argument("--root", type=Path, default=Path("/input"))
    p_start.add_argument("--work", type=Path, default=Path("/app/work"))
    p_start.add_argument("--out", type=Path, default=Path("/app/output"))

    p_insp = sub.add_parser("inspect", help="Read extracted texts or citation pool entries selectively")
    p_insp.add_argument("--work", type=Path, default=Path("/app/work"))
    p_insp.add_argument("--file", type=str, default="", help="Substring filter for extracted_texts filename")
    p_insp.add_argument("--keyword", type=str, default="", help="Keyword/section filter inside text")
    p_insp.add_argument("--max-chars", type=int, default=6000)
    p_insp.add_argument("--citations", action="store_true", help="List citation_pool.json with abstracts/notes")

    p_fin = sub.add_parser("finalize", help="Verify quotes/citations/numbers, compile outputs, and run selfcheck")
    p_fin.add_argument("--case", type=Path, default=Path("/input/case.json"))
    p_fin.add_argument("--work", type=Path, default=Path("/app/work"))
    p_fin.add_argument("--out", type=Path, default=Path("/app/output"))

    p_chk = sub.add_parser("selfcheck", help="Run 12-gate verification check standalone")
    p_chk.add_argument("--work", type=Path, default=Path("/app/work"))
    p_chk.add_argument("--out", type=Path, default=Path("/app/output"))

    args = ap.parse_args()
    if args.cmd == "start":
        return run_start(args.case, args.task, args.root, args.work, args.out)
    if args.cmd == "inspect":
        return run_inspect(args.work, args.file, args.keyword, args.max_chars, args.citations)
    if args.cmd == "finalize":
        try:
            res = compile_deliverables(args.case, args.work, args.out)
        except Exception as exc:  # last-resort guard: never leave the harness without a result.json
            import traceback
            _err = f"{type(exc).__name__}: {exc}"
            _tb = traceback.format_exc(limit=6)
            try:
                _case_obj = {}
                if args.case and args.case.exists():
                    try:
                        _case_obj = json.loads(args.case.read_text(encoding="utf-8-sig", errors="replace"))
                    except Exception:
                        _case_obj = {}
                _cid = str(_case_obj.get("case_id") or "case_unknown")
                _contract = _case_obj.get("output_contract")
                _fallback = {
                    "case_id": _cid,
                    "status": "partial",
                    "status_reason": (
                        "Deterministic compilation raised an unexpected error after the start stage; "
                        "the start-stage partial deliverables remain on disk and are honest. Agent should fix "
                        "writing_plan.json (or hand-write result.json per the output contract) and re-run finalize."
                    ),
                    "introduction": "",
                    "related_work": "",
                    "references": [],
                    "change_records": [],
                    "uncertainty": [
                        {"type": "compiler_error", "detail": _err, "traceback_tail": _tb[-1200:]},
                        {"type": "material_gap", "detail": "Full four-section compilation did not complete; see compiler_error above."},
                    ],
                    "human_confirm": [],
                    "compiler_error": _err,
                }
                if isinstance(_contract, dict):
                    for _k, _v in _contract.items():
                        _fallback.setdefault(str(_k), None)
                        if str(_k) == "status":
                            _fallback["status"] = "partial"
                (args.out / "result.json").write_text(
                    json.dumps(_fallback, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception:
                pass
            print(json.dumps({
                "stage": "finalize",
                "status": "compiler_error",
                "error": _err,
                "recovery": "A partial result.json was written; fix writing_plan.json or hand-write result.json per the output contract, then re-run finalize.",
                "traceback_tail": _tb[-1200:],
            }, ensure_ascii=False, indent=2))
            return 2
        rep = run_selfcheck(args.work, args.out)
        print(json.dumps({
            "stage": "finalize",
            "case_id": res["case_id"],
            "result_status": res["status"],
            "status_reason": res["status_reason"],
            "selfcheck_passed": rep["passed"],
            "fail_count": rep["fail_count"],
            "warn_count": rep["warn_count"],
            "failed_checks": [
                {"check": c["check"], "detail": c["detail"], "fix_hint": c["fix_hint"]}
                for c in rep["checks"] if c["severity"] == "fail"
            ],
        }, ensure_ascii=False, indent=2))
        return 0 if rep["passed"] else 2
    if args.cmd == "selfcheck":
        rep = run_selfcheck(args.work, args.out)
        print(json.dumps({"passed": rep["passed"], "fail_count": rep["fail_count"], "warn_count": rep["warn_count"]}, ensure_ascii=False))
        return 0 if rep["passed"] else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
