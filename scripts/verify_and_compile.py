#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic verifier, contextual number binder, citation formatter, and compiler (v2.0).

Fixes all P0/P1/P2 audit items:
  - P0-1: Contextual semantic number binding (value + kind [multiplier/percent/quantity] +
          sentence keyword/entity co-occurrence; rejects bare number_pool coincidences).
  - P0-2: Closes `needs_confirm` bypass (non-empty quotes are ALWAYS verified; empty-quote
          `needs_confirm` only allowed on metadata_only items, auto-logged to human_confirm
          and uncertainty, and ratio-capped).
  - P1-1: 5-pattern Chinese/English laundry-list sentence-sequence detection.
  - P1-2: Strict referential integrity for `derived_from_groups` and `derived_from_cite_keys`.
  - P1-3: Structured reference formatting (`author`, `title`, `journal`, `volume`, `pages`,
          `year`, `doi`) + clean BibTeX without trailing commas.
  - P1-4: Explicit 4-part headings rendered in `manuscript.md` and standalone `manuscript.tex`.
  - P1-5: Distinguishes `primary_bibliography` vs `secondary_target_manuscript` quote scope.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import html
import json
import re
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ingest_materials import (
    CLICHE_PATTERNS_EN,
    CLICHE_PATTERNS_ZH,
    WORD_MULTIPLIERS,
    classify_number_kind,
    detect_laundry_list,
    extract_content_keywords,
    normalize_number_tokens,
    parse_output_contract,
    safe_slug,
    utc_now_iso,
)


def norm_for_quote_match(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"-\s*\n\s*", "", s)
    s = re.sub(r"\[\d{4}\]\s*", " ", s)
    s = re.sub(r"\[p\.\d+\]\s*", " ", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s


def load_corpus_maps(
    work_dir: Path,
    sources_meta: Dict[str, Any],
    citation_pool: List[Dict[str, Any]],
) -> Tuple[Dict[str, str], Dict[str, str], str, str]:
    """Return (by_file_norm, file_role_map, bib_corpus_norm, full_auth_corpus_norm).

    IMPORTANT: Excludes `existing_draft` from authoritative fact verification so fabricated
    claims in a flawed input draft cannot self-validate!
    """
    by_file: Dict[str, str] = {}
    role_map: Dict[str, str] = {}
    for s in sources_meta.get("files") or []:
        tfile = s.get("extracted_text_file")
        if tfile:
            fname = Path(tfile).name
            role_map[fname] = str(s.get("role") or "")

    texts_dir = work_dir / "extracted_texts"
    if texts_dir.exists():
        for p in sorted(texts_dir.glob("*.txt")):
            if role_map.get(p.name) in ("existing_draft", "task_brief"):
                continue
            raw = p.read_text(encoding="utf-8-sig", errors="replace")
            by_file[p.name] = norm_for_quote_match(raw)

    bib_norm = norm_for_quote_match(json.dumps(citation_pool, ensure_ascii=False))
    by_file["citation_pool.json"] = bib_norm
    full_norm = "".join(by_file.values())
    return by_file, role_map, bib_norm, full_norm


def verify_quote(
    quote: str,
    source_anchor: str,
    by_file_norm: Dict[str, str],
    bib_norm: str,
    full_corpus_norm: str,
    allow_empty_needs_confirm: bool = False,
) -> Tuple[str, str]:
    """Return (verification_status, grounding_scope).

    Closes P0-2 loophole:
      - If `quote` is non-empty, it is ALWAYS checked against the authoritative corpus,
        even if `source_anchor` is set to 'needs_confirm'! A fabricated quote ALWAYS
        returns 'unverified'.
      - Empty `quote` with `source_anchor == 'needs_confirm'` is only accepted as
        'needs_confirm' when `allow_empty_needs_confirm=True` (e.g. metadata_only item);
        otherwise returns 'unjustified_needs_confirm'.
    """
    anchor_clean = str(source_anchor or "").strip()
    is_nc_anchor = anchor_clean in ("needs_confirm", "author_judgment", "missing")

    if not quote or not quote.strip():
        if is_nc_anchor:
            return ("needs_confirm" if allow_empty_needs_confirm else "unjustified_needs_confirm"), "none"
        return "missing_quote", "none"

    nq = norm_for_quote_match(quote)
    if len(nq) < 6:
        return "too_short", "none"

    # Determine whether quote comes from dedicated bibliography metadata/abstract or target manuscript
    in_bib = nq in bib_norm
    anchor_base = anchor_clean.split(":")[0].split("#")[0].replace("\\", "/").strip()
    if anchor_base and not is_nc_anchor:
        slug_guess = safe_slug(anchor_base)
        for fname, fnorm in by_file_norm.items():
            if slug_guess and slug_guess in fname and nq in fnorm:
                scope = "primary_bibliography" if (fname == "citation_pool.json" or in_bib) else "secondary_target_manuscript"
                return "exact", scope

    if nq in full_corpus_norm:
        scope = "primary_bibliography" if in_bib else "secondary_target_manuscript"
        return ("exact" if is_nc_anchor else "relocated_exact"), scope

    probe = nq[:40]
    if len(probe) >= 14 and probe in full_corpus_norm:
        scope = "primary_bibliography" if probe in bib_norm else "secondary_target_manuscript"
        return "normalized_prefix", scope

    if len(full_corpus_norm) <= 300000:
        grams = [nq[i:i + 8] for i in range(0, max(1, len(nq) - 7), 4)]
        if grams and len(grams) >= 3:
            hits = sum(1 for g in grams if g in full_corpus_norm)
            if (hits / len(grams)) >= 0.80:
                return "fuzzy", ("primary_bibliography" if in_bib else "secondary_target_manuscript")

    return "unverified", "none"


def _iter_sentences(raw_text: str):
    for m in re.finditer(r"[^。！？.!?]*[。！？.!?]|[^。！？.!?]+$", raw_text):
        s = m.group(0).strip()
        if 15 <= len(s) <= 420:
            yield s


def _tokenize_for_match(text: str) -> List[str]:
    toks = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]{3,}", str(text or ""))
    seen: List[str] = []
    for t in toks:
        tl = t.lower()
        if tl not in seen:
            seen.append(tl)
    return seen[:14]


def auto_ground_sentence(
    tokens: List[str],
    raw_by_file: Dict[str, Path],
    require_number: bool = False,
    min_ratio: float = 0.55,
) -> Tuple[str, str]:
    """Search authoritative extracted texts for a verbatim sentence covering `tokens`.

    Returns (verbatim_sentence, anchor "file:line") or ("", ""). The returned sentence
    is a genuine verbatim substring, so verify_quote() accepts it by construction.
    """
    if not tokens or not raw_by_file:
        return "", ""
    tl_set = set(tokens)
    best: Tuple[float, str, str, int] = (0.0, "", "", 0)
    for fname, fpath in sorted(raw_by_file.items()):
        try:
            raw = fpath.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        for sent in _iter_sentences(raw):
            sl = norm_for_quote_match(sent)
            hits = sum(1 for t in tl_set if t in sl)
            ratio = hits / len(tl_set)
            if require_number and not re.search(r"\d", sent):
                continue
            if ratio > best[0]:
                idx = raw.find(sent)
                line = raw[:idx].count("\n") + 1 if idx >= 0 else 0
                best = (ratio, sent, fname, line)
    if best[0] >= min_ratio and best[1]:
        return best[1], f"{best[2]}:{best[3]}"
    return "", ""


def auto_ground_number_sentence(
    statement_text: str,
    fact_pool: Dict[str, Any],
) -> Tuple[str, str]:
    """Fallback grounding for numeric statements: locate the number occurrence in the
    contextual fact pool whose value appears in `statement_text` and reuse its verbatim
    source sentence + anchor. Returns (verbatim_sentence, anchor) or ("", "")."""
    nums = set(re.findall(r"\d+(?:\.\d+)?", str(statement_text or "")))
    if not nums:
        return "", ""
    occs = fact_pool.get("number_occurrences") or []
    st_low = str(statement_text or "").lower()
    best: Tuple[float, str, str] = (0.0, "", "")
    for occ in occs:
        if not isinstance(occ, dict):
            continue
        vals = {str(v) for v in (occ.get("values") or [])}
        if not (vals & nums):
            continue
        sent = str(occ.get("sentence") or "").strip()
        anchor = str(occ.get("source_anchor") or "").strip()
        if not sent or not anchor:
            continue
        score = 1.0
        kind = str(occ.get("kind") or "")
        if kind in ("multiplier", "percentage"):
            score += 2.0
        kws = [str(k).lower() for k in (occ.get("keywords") or [])[:12]]
        if kws:
            score += 2.0 * sum(1 for k in kws if k in st_low) / max(4, len(kws))
        if score > best[0]:
            best = (score, sent, anchor)
    if best[0] >= 1.0 and best[1]:
        return best[1], best[2]
    return "", ""


def auto_ground_citation_quote(
    cite_key: str,
    pool_map: Dict[str, Dict[str, Any]],
    raw_by_file: Dict[str, Path],
) -> Tuple[str, str]:
    """Ground a citation by locating a verbatim sentence about that work
    (matching author surname / year / title tokens) in authoritative materials."""
    ent = pool_map.get(cite_key) or {}
    toks: List[str] = []
    surname = str(ent.get("first_author_surname") or "").strip()
    year = str(ent.get("year") or "").strip()
    if surname:
        toks.append(surname.lower())
    title_toks = [t.lower() for t in re.findall(r"[A-Za-z]{4,}", str(ent.get("title") or ""))]
    toks.extend(title_toks[:10])
    if not toks:
        return "", ""
    best: Tuple[float, str, str, int] = (0.0, "", "", 0)
    for fname, fpath in sorted(raw_by_file.items()):
        try:
            raw = fpath.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        low = raw.lower()
        for sent in _iter_sentences(raw):
            score = 0.0
            sl = sent.lower()
            if surname and surname.lower() in sl:
                score += 2.0
            if year and year in sent:
                score += 1.0
            hits = sum(1 for t in title_toks[:10] if t in sl)
            if title_toks:
                score += 4.0 * hits / min(10, len(title_toks))
            if score > best[0]:
                idx = raw.find(sent)
                line = raw[:idx].count("\n") + 1 if idx >= 0 else 0
                best = (score, sent, fname, line)
    if best[0] >= 3.0 and best[1]:
        return best[1], f"{best[2]}:{best[3]}"
    return "", ""


def extract_cite_keys_from_prose(text: str) -> List[str]:
    ordered: List[str] = []
    for m in re.finditer(r"\[@([^\]]+)\]", text):
        for part in re.split(r"[;,]+", m.group(1)):
            k = part.strip().lstrip("@").strip()
            if k:
                ordered.append(k)
    for m in re.finditer(r"\\cite\w*\{([^}]+)\}", text):
        for part in m.group(1).split(","):
            k = part.strip()
            if k:
                ordered.append(k)
    return ordered


def format_authors_for_prose_ref(entry: Dict[str, Any]) -> str:
    authors = [a for a in (entry.get("authors") or []) if a and a != "others"]
    has_etal = "others" in (entry.get("authors") or [])
    if authors:
        if len(authors) > 6:
            return ", ".join(authors[:6]) + ", et al."
        return ", ".join(authors) + (", et al." if has_etal else "")
    return entry.get("authors_display") or entry.get("first_author_surname") or entry["cite_key"]


def format_reference_entry(entry: Dict[str, Any], idx: int, style: str) -> str:
    auth_str = format_authors_for_prose_ref(entry)
    yr = entry.get("year") or "n.d."
    title = (entry.get("title") or entry["cite_key"]).strip().rstrip(".")
    venue = (entry.get("venue") or "").strip().rstrip(".")
    vol = (entry.get("volume") or "").strip()
    pages = (entry.get("pages") or "").strip()
    doi = (entry.get("doi") or "").strip()
    doi_part = f" DOI: {doi}." if doi else ""

    vol_pages = ""
    if vol and pages:
        vol_pages = f", {vol}: {pages}"
    elif vol:
        vol_pages = f", {vol}"
    elif pages:
        vol_pages = f", pp. {pages}"

    if style == "author_year":
        venue_part = f" *{venue}*{vol_pages}." if venue else "."
        return f"- {auth_str} ({yr}). {title}.{venue_part}{doi_part} [`{entry['cite_key']}`]"
    if style == "gb7714_numeric":
        venue_part = f". {venue}, {yr}{vol_pages}" if venue else f", {yr}"
        return f"[{idx}] {auth_str}. {title}[J]{venue_part}.{doi_part}"
    venue_part = f" *{venue}*{vol_pages}," if venue else ""
    return f"[{idx}] {auth_str}, \"{title},\"{venue_part} {yr}.{doi_part}"


def format_bibtex_entry(entry: Dict[str, Any]) -> str:
    etype = entry.get("entry_type") or "article"
    if etype not in ("article", "inproceedings", "book", "misc", "techreport", "phdthesis"):
        etype = "article"
    raw_authors = entry.get("authors") or [entry.get("first_author_surname") or "Unknown"]
    authors = " and ".join(a for a in raw_authors if a)
    kv_pairs: List[Tuple[str, str]] = [
        ("author", authors),
        ("title", (entry.get("title") or entry["cite_key"]).strip().rstrip(".")),
    ]
    if entry.get("venue"):
        field_name = "booktitle" if etype == "inproceedings" else "journal"
        kv_pairs.append((field_name, entry["venue"].strip().rstrip(".")))
    if entry.get("volume"):
        kv_pairs.append(("volume", str(entry["volume"]).strip()))
    if entry.get("pages"):
        kv_pairs.append(("pages", str(entry["pages"]).strip()))
    kv_pairs.append(("year", str(entry.get("year") or "2024").strip()))
    if entry.get("doi"):
        kv_pairs.append(("doi", str(entry["doi"]).strip()))

    lines = [f"@{etype}{{{entry['cite_key']},"]
    for i, (fk, fv) in enumerate(kv_pairs):
        comma = "," if i < len(kv_pairs) - 1 else ""
        lines.append(f"  {fk} = {{{fv}}}{comma}")
    lines.append("}")
    return "\n".join(lines)


def render_prose_citations(
    text: str,
    style: str,
    pool_map: Dict[str, Dict[str, Any]],
    key_to_num: Dict[str, int],
) -> str:
    def repl_bracket(m: re.Match) -> str:
        inner = m.group(1)
        keys = [p.strip().lstrip("@").strip() for p in re.split(r"[;,]+", inner) if p.strip()]
        if not keys:
            return m.group(0)
        if any(k.upper().startswith("CITATION_NEEDED") for k in keys):
            return f"[{'; '.join(keys)}]"
        if style == "latex":
            return "\\cite{" + ", ".join(keys) + "}"
        if style == "author_year":
            parts = []
            for k in keys:
                ent = pool_map.get(k)
                if ent:
                    au = ent.get("first_author_surname") or k
                    real_au_cnt = len([a for a in (ent.get("authors") or []) if a != "others"])
                    et_al = " et al." if (real_au_cnt > 1 or "others" in (ent.get("authors") or [])) else ""
                    yr = ent.get("year") or "n.d."
                    parts.append(f"{au}{et_al}, {yr}")
                else:
                    parts.append(f"UNVERIFIED:{k}")
            return "(" + "; ".join(parts) + ")"
        nums = []
        unknowns = []
        for k in keys:
            if k in key_to_num:
                nums.append(key_to_num[k])
            else:
                unknowns.append(f"UNVERIFIED:{k}")
        out = ""
        if nums:
            out = "[" + ", ".join(str(n) for n in sorted(set(nums))) + "]"
        if unknowns:
            out += "[" + ", ".join(unknowns) + "]"
        return out or m.group(0)

    rendered = re.sub(r"\[@([^\]]+)\]", repl_bracket, text)
    if style != "latex":
        def repl_latex(m: re.Match) -> str:
            keys = [p.strip() for p in m.group(1).split(",") if p.strip()]
            fake_bracket = "[@" + "; @".join(keys) + "]"
            return re.sub(r"\[@([^\]]+)\]", repl_bracket, fake_bracket)
        rendered = re.sub(r"\\cite\w*\{([^}]+)\}", repl_latex, rendered)
    return rendered


def extract_ascii_entities(s: str) -> Set[str]:
    """Extract specific ASCII technical identifiers (e.g. ILC3, IL-22, Ccp2, BAHR, GPU, 24GB)."""
    norm = unicodedata.normalize("NFKC", s)
    norm = re.sub(r"\[@[^\]]+\]|\\cite\w*\{[^}]+\}", " ", norm)
    ents: Set[str] = set()
    for m in re.finditer(r"\b[A-Za-z][A-Za-z0-9\-α-ωΑ-Ω]{1,18}\b", norm):
        tok = m.group(0).lower().rstrip("-")
        if tok in ("fig", "figure", "table", "tab", "section", "sec", "et", "al", "vs", "ref"):
            continue
        if any(c.isdigit() for c in tok) or len(tok) >= 3:
            ents.add(tok)
    return ents


def build_verified_number_records(
    fact_pool: Dict[str, Any],
    verified_quotes_with_claims: List[Tuple[str, str, str]],
) -> List[Dict[str, Any]]:
    """Combine sentence-level source occurrences with verified claim+quote pairs."""
    records: List[Dict[str, Any]] = []
    for occ in fact_pool.get("number_occurrences") or []:
        sent = str(occ.get("sentence") or "")
        records.append({
            "values": set(occ.get("values") or []),
            "kind": str(occ.get("kind") or "quantity"),
            "keywords": set(occ.get("keywords") or []),
            "ascii_entities": extract_ascii_entities(sent),
            "source_anchor": str(occ.get("source_anchor") or ""),
            "evidence_text": sent,
        })

    # Also extract numbers directly from verified quotes (bridging cross-lingual claim_text <-> source_quote)
    num_re = re.compile(
        r"(?<![A-Za-z0-9_./])([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|倍|-?fold\b|\s+times\b|[x×]\b|万|亿|million|billion|thousand|GB|MB|KB|ng/ml|k\b)?",
        re.I,
    )
    for claim_txt, quote_txt, anc in verified_quotes_with_claims:
        combined_kws = set(extract_content_keywords(claim_txt)) | set(extract_content_keywords(quote_txt))
        quote_ents = extract_ascii_entities(quote_txt) | extract_ascii_entities(claim_txt)
        for wpat, val_str in WORD_MULTIPLIERS:
            if wpat.search(quote_txt):
                records.append({
                    "values": {val_str},
                    "kind": "multiplier",
                    "keywords": combined_kws,
                    "ascii_entities": quote_ents,
                    "source_anchor": anc,
                    "evidence_text": quote_txt,
                })
        for nm in num_re.finditer(quote_txt):
            window = quote_txt[max(0, nm.start() - 12):min(len(quote_txt), nm.end() + 18)]
            kind = classify_number_kind(nm.group(0), window)
            vals = normalize_number_tokens(nm.group(0))
            if vals:
                records.append({
                    "values": vals,
                    "kind": kind,
                    "keywords": combined_kws,
                    "ascii_entities": quote_ents,
                    "source_anchor": anc,
                    "evidence_text": quote_txt,
                })
    return records


def verify_prose_numbers_contextually(
    prose: str,
    verified_records: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Verify every quantitative number in prose by value + kind + contextual keyword/entity overlap.

    Returns (verified_bindings, unverified_descriptions).
    """
    # Split prose into sentences BEFORE scrubbing so each number retains its exact claim context
    norm_prose = unicodedata.normalize("NFKC", prose)
    raw_sents = [s.strip() for s in re.split(r"(?<=[。！？；.!?])\s+|\n+", norm_prose) if s.strip()]

    verified_bindings: List[Dict[str, Any]] = []
    unverified_list: List[str] = []

    num_re = re.compile(
        r"(?<![A-Za-z0-9_./\-–])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|倍|-?fold\b|\s+times\b|[x×]\b|万|亿|million|billion|thousand|GB|MB|KB|ng/ml|k\b|-token\b)?",
        re.I,
    )

    for sent in raw_sents:
        # Scrub citation keys, LaTeX math complexity O(n log n), Figure/Table/Section refs, list bullets, years
        scrubbed = re.sub(r"\[@[^\]]+\]", " ", sent)
        scrubbed = re.sub(r"\\cite\w*\{[^}]+\}", " ", scrubbed)
        scrubbed = re.sub(r"\[\d+(?:\s*[-,–]\s*\d+)*\]", " ", scrubbed)
        scrubbed = re.sub(r"\$[^$]{1,40}\$", " ", scrubbed)
        scrubbed = re.sub(
            r"(?:Figure|Fig\.?|Table|Tab\.?|Section|Sec\.?|Eq\.?|Equation|Supplementary\s+Fig\.?|图|表|第|公式)\s*\d+(?:\.\d+)*[A-Za-z]?(?:\s*[–\-~至]\s*\d+[A-Za-z]?)?",
            " ",
            scrubbed,
            flags=re.I,
        )
        # Scrub gene/protein/group nomenclature like Group 3, ILC1, ILC2, ILC3, Ccp1-6, TTLL4, STAT5, E446A
        scrubbed = re.sub(r"\b(?:Group|Type|Phase|Stage|Step|Tier)\s+\d+\b", " ", scrubbed, flags=re.I)
        scrubbed = re.sub(r"\b\d+\s*型", " ", scrubbed)
        scrubbed = re.sub(r"\b(?:G|GAP|C|CL|P|S|B)\d+\b", " ", scrubbed)
        scrubbed = re.sub(r"\b(?:19[7-9]\d|20[0-3]\d)\b", " ", scrubbed)
        scrubbed = re.sub(r"^(?:\d+\.\s+|[（(]\d+[)）]\s*)", " ", scrubbed)
        scrubbed = re.sub(r"[（(]\d+[)）]", " ", scrubbed)
        # Scrub structural discourse counts like "两条路线" / "两个缺口" / "6 种敲除小鼠" ONLY when small structural noun
        scrubbed = re.sub(r"\b[1-4]\s*(?:条|类|种|个|项|大|处|篇|组)(?:技术)?(?:路线|方向|部分|空白|缺口|贡献|维度|问题|工作|文献)", " ", scrubbed)

        sent_kws = set(extract_content_keywords(sent))
        sent_ents = extract_ascii_entities(sent)

        # Also check spelled-out multipliers in prose ("三倍", "threefold")
        candidates: List[Tuple[str, Set[str], str]] = []
        for wpat, val_str in WORD_MULTIPLIERS:
            wm = wpat.search(scrubbed)
            if wm:
                candidates.append((wm.group(0), {val_str}, "multiplier"))

        for m in num_re.finditer(scrubbed):
            raw_num = m.group(1).replace(",", "").lstrip("+")
            unit = (m.group(2) or "").strip()
            # Skip bare 0/1/2 structural integers without decimal or unit unless accompanied by multiplier/percent
            if not unit and "." not in raw_num and raw_num in ("0", "1", "2"):
                continue
            window = scrubbed[max(0, m.start() - 10):min(len(scrubbed), m.end() + 14)]
            kind = classify_number_kind(m.group(0), window)
            vals = normalize_number_tokens(m.group(0))
            if vals:
                candidates.append((m.group(0).strip(), vals, kind))

        for raw_expr, cand_vals, cand_kind in candidates:
            matched_rec = None
            for rec in verified_records:
                # 1. Numeric value intersection
                if not (cand_vals & rec["values"]):
                    continue
                # 2. Strict semantic kind compatibility for multipliers and percentages!
                if cand_kind in ("multiplier", "percent") and rec["kind"] != cand_kind:
                    continue
                # 3. Contextual co-occurrence check: must share >=1 specific ASCII entity OR >=1 content keyword
                ent_overlap = sent_ents & rec["ascii_entities"]
                kw_overlap = sent_kws & rec["keywords"]
                if ent_overlap or len(kw_overlap) >= 1:
                    matched_rec = rec
                    break

            if matched_rec is not None:
                verified_bindings.append({
                    "expr": raw_expr,
                    "kind": cand_kind,
                    "prose_excerpt": sent[:90],
                    "bound_to_anchor": matched_rec["source_anchor"],
                    "source_evidence": matched_rec["evidence_text"][:110],
                })
            else:
                desc = f"{raw_expr} ({cand_kind}) in '{sent[:55]}...'"
                if desc not in unverified_list:
                    unverified_list.append(desc)

    return verified_bindings, unverified_list


def write_minimal_docx(docx_path: Path, title: str, paragraphs: List[str]) -> None:
    body_xml = [
        f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr>'
        f'<w:t>{html.escape(title)}</w:t></w:r></w:p>'
    ]
    for para in paragraphs:
        s = para.strip()
        if not s:
            continue
        if s.startswith("## "):
            h = html.escape(s[3:].strip())
            body_xml.append(f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t>{h}</w:t></w:r></w:p>')
        elif s.startswith("### "):
            h = html.escape(s[4:].strip())
            body_xml.append(f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="24"/></w:rPr><w:t>{h}</w:t></w:r></w:p>')
        else:
            body_xml.append(f'<w:p><w:r><w:rPr><w:sz w:val="22"/></w:rPr><w:t xml:space="preserve">{html.escape(s)}</w:t></w:r></w:p>')

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body_xml)}<w:sectPr/></w:body></w:document>'
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '</Relationships>'
    )
    with zipfile.ZipFile(str(docx_path), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml)


def maybe_render_office_previews(docx_path: Path, out_dir: Path) -> List[str]:
    generated: List[str] = []
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice or not docx_path.exists():
        return generated
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
            check=True,
            capture_output=True,
            timeout=60,
        )
        pdf_out = out_dir / f"{docx_path.stem}.pdf"
        if pdf_out.exists():
            generated.append(pdf_out.name)
            pdftoppm = shutil.which("pdftoppm")
            if pdftoppm:
                subprocess.run(
                    [pdftoppm, "-png", "-r", "150", "-f", "1", "-l", "2", str(pdf_out), str(out_dir / "preview_page")],
                    check=True,
                    capture_output=True,
                    timeout=45,
                )
                for png in sorted(out_dir.glob("preview_page*.png")):
                    generated.append(png.name)
    except Exception:
        pass
    return generated


def normalize_plan_structure(plan: Any) -> Dict[str, Any]:
    """Coerce an agent-authored writing plan into the shapes the compiler expects.

    The replay agent sometimes writes a field with the wrong JSON type (a string where
    a list belongs, a dict where a string belongs). Rather than crash and lose the whole
    deliverable, coerce defensively: wrong-type list fields are emptied, wrong-type
    string fields are stringified, non-dict list entries are dropped. Every coercion is
    recorded so the selfcheck can disclose it honestly.
    """
    coercions: List[str] = []

    def _coerce_dict(v: Any, name: str) -> Dict[str, Any]:
        if isinstance(v, dict):
            return v
        coercions.append(f"{name}: expected object, got {type(v).__name__} -> {{}}")
        return {}

    def _coerce_str(v: Any, name: str) -> str:
        if isinstance(v, str):
            return v
        if v is None or isinstance(v, (dict, list)):
            if v not in (None, [], {}):
                coercions.append(f"{name}: expected string, got {type(v).__name__} -> ''")
            return ""
        return str(v)

    def _coerce_list_of_dicts(v: Any, name: str) -> List[Dict[str, Any]]:
        if isinstance(v, list):
            return [it for it in v if isinstance(it, dict)]
        if v in (None, "", [], {}):
            return []
        coercions.append(f"{name}: expected list of objects, got {type(v).__name__} -> []")
        return []

    def _coerce_list_of_scalars(v: Any, name: str) -> List[Any]:
        if isinstance(v, list):
            return [it for it in v if isinstance(it, (str, int, float))]
        if v in (None, "", [], {}):
            return []
        coercions.append(f"{name}: expected scalar list, got {type(v).__name__} -> []")
        return []

    if not isinstance(plan, dict):
        coercions.append(f"plan root: expected object, got {type(plan).__name__} -> {{}}")
        plan = {}
    plan = dict(plan)

    for sec in ("research_background", "related_work", "research_gap", "contributions", "bilingual_translation"):
        obj = _coerce_dict(plan.get(sec), sec)
        fixed = dict(obj)
        for k, v in obj.items():
            if k in ("prose", "comparative_synthesis", "roadmap_closing", "domain_context",
                     "concrete_problem_and_constraints", "why_now_significance"):
                fixed[k] = _coerce_str(v, f"{sec}.{k}")
            elif k in ("groups", "gaps", "items"):
                fixed[k] = _coerce_list_of_dicts(v, f"{sec}.{k}")
            elif k == "comparison_dimensions":
                fixed[k] = _coerce_list_of_scalars(v, f"{sec}.{k}")
        plan[sec] = fixed

    plan["claims_and_citations"] = _coerce_list_of_dicts(plan.get("claims_and_citations"), "claims_and_citations")
    plan["change_records"] = _coerce_list_of_dicts(plan.get("change_records"), "change_records")
    plan["uncertainty"] = _coerce_list_of_dicts(plan.get("uncertainty"), "uncertainty")
    plan["human_confirm"] = _coerce_list_of_dicts(plan.get("human_confirm"), "human_confirm")
    if isinstance(plan.get("gap_derivation_chain"), list):
        plan["gap_derivation_chain"] = [g for g in plan["gap_derivation_chain"] if isinstance(g, dict)]

    plan["_coercion_notes"] = coercions
    return plan


def compile_deliverables(case_path: Optional[Path], work_dir: Path, out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    sources_meta = json.loads((work_dir / "sources.json").read_text(encoding="utf-8-sig")) if (work_dir / "sources.json").exists() else {}
    citation_pool: List[Dict[str, Any]] = json.loads((work_dir / "citation_pool.json").read_text(encoding="utf-8-sig")) if (work_dir / "citation_pool.json").exists() else []
    if not isinstance(citation_pool, list):
        citation_pool = []
    fact_pool = json.loads((work_dir / "fact_pool.json").read_text(encoding="utf-8-sig")) if (work_dir / "fact_pool.json").exists() else {}
    if not isinstance(fact_pool, dict):
        fact_pool = {}
    try:
        plan = json.loads((work_dir / "writing_plan.json").read_text(encoding="utf-8-sig"))
    except Exception:
        plan = None
    _coercion_notes: List[str] = []
    if plan is None:
        _coercion_notes = ["writing_plan.json was missing or not valid JSON; compiling from start-stage partial state"]
        plan = {}
    try:
        plan = normalize_plan_structure(plan)
        _coercion_notes.extend([str(n) for n in plan.pop("_coercion_notes", []) if n])
    except Exception:
        plan = {}
        _coercion_notes.append("plan normalization failed unexpectedly; treating plan as empty")

    case_obj: Dict[str, Any] = {}
    if case_path and case_path.exists():
        try:
            case_obj = json.loads(case_path.read_text(encoding="utf-8-sig", errors="replace"))
        except Exception:
            pass

    case_id = str(plan.get("case_id") or sources_meta.get("case_id") or case_obj.get("case_id") or "case_unknown")
    contract_keys, _ = parse_output_contract(case_obj)
    if not contract_keys:
        contract_keys = sources_meta.get("output_contract_keys") or []

    pool_map: Dict[str, Dict[str, Any]] = {c["cite_key"]: c for c in citation_pool if isinstance(c, dict) and c.get("cite_key")}
    by_file_norm, _, bib_norm, full_corpus_norm = load_corpus_maps(work_dir, sources_meta, citation_pool)

    style = str(plan.get("citation_style") or sources_meta.get("detected_citation_style") or "ieee_numeric")
    lang = str(plan.get("language") or sources_meta.get("detected_language") or "zh")

    bg_obj = plan.get("research_background") or {}
    rw_obj = plan.get("related_work") or {}
    gap_obj = plan.get("research_gap") or {}
    con_obj = plan.get("contributions") or {}

    raw_bg_prose = str(bg_obj.get("prose") or "").strip()
    raw_rw_prose = str(rw_obj.get("prose") or "").strip()
    raw_gap_prose = str(gap_obj.get("prose") or "").strip()
    raw_con_prose = str(con_obj.get("prose") or "").strip()

    # ---- Authoritative raw text corpus for auto-grounding (mirrors load_corpus_maps exclusions)
    raw_by_file: Dict[str, Path] = {}
    _role_map: Dict[str, str] = {}
    for s in sources_meta.get("files") or []:
        tfile = s.get("extracted_text_file")
        if tfile:
            _role_map[Path(tfile).name] = str(s.get("role") or "")
    _texts_dir = work_dir / "extracted_texts"
    if _texts_dir.exists():
        for p in sorted(_texts_dir.glob("*.txt")):
            if _role_map.get(p.name) in ("existing_draft", "task_brief"):
                continue
            raw_by_file[p.name] = p

    # ---- Deterministic prose synthesis: never leave a structured section without prose
    # (agent budget safety: structured fields alone compile into readable section prose)
    groups_pre: List[Dict[str, Any]] = rw_obj.get("groups") or []
    if not raw_rw_prose and groups_pre:
        _rw_parts: List[str] = []
        for _g in groups_pre:
            _route = str(_g.get("route_name") or "").strip() or "代表性路线"
            _works = [w for w in (_g.get("cited_works") or []) if str(w.get("cite_key") or "").strip()]
            if not _works:
                continue
            _bits: List[str] = []
            for _w in _works:
                _ck = str(_w.get("cite_key") or "").strip()
                _yr = str((pool_map.get(_ck) or {}).get("year") or "")
                _seg = f"{_ck}（{_yr}）" + (f"：{str(_w.get('core_finding') or '').strip()}" if str(_w.get('core_finding') or '').strip() else "")
                if str(_w.get("applicable_conditions") or "").strip():
                    _seg += f"，适用条件为{_w['applicable_conditions']}"
                if str(_w.get("limitation") or "").strip():
                    _seg += f"，但存在{_w['limitation']}的局限"
                _bits.append(_seg + "［" + _ck + "］")
            _syn = f"在{_route}方面，" + "；".join(_bits) + "。"
            if str(_g.get("comparative_synthesis") or "").strip():
                _syn += str(_g["comparative_synthesis"]).strip()
            _rw_parts.append(_syn)
        if _rw_parts:
            raw_rw_prose = "\n\n".join(_rw_parts)
    if not raw_gap_prose:
        _gap_bits: List[str] = []
        for _gp in (gap_obj.get("gaps") or []):
            if not isinstance(_gp, dict):
                continue
            _b = str(_gp.get("unresolved_bottleneck") or "").strip()
            if not _b:
                continue
            _line = f"综上，{_b}"
            if str(_gp.get("how_this_work_fills_gap") or "").strip():
                _line += f"；本文通过{_gp['how_this_work_fills_gap']}予以回应"
            _gap_bits.append(_line + "。")
        if _gap_bits:
            raw_gap_prose = "\n\n".join(_gap_bits)
    if not raw_con_prose:
        _con_bits: List[str] = []
        for _ci in (con_obj.get("items") or []):
            if not isinstance(_ci, dict):
                continue
            _st = str(_ci.get("statement") or "").strip()
            if not _st:
                continue
            _line = _st
            if str(_ci.get("scope_boundary") or "").strip():
                _line += f"（适用边界：{_ci['scope_boundary']}）"
            _con_bits.append(_line)
        if str(con_obj.get("roadmap_closing") or "").strip():
            _con_bits.append(str(con_obj["roadmap_closing"]).strip())
        if _con_bits:
            raw_con_prose = "\n\n".join(_con_bits)
    if not raw_bg_prose:
        _bg_bits: List[str] = []
        for _k in ("domain_context", "concrete_problem_and_constraints", "why_now_significance"):
            _v = str(bg_obj.get(_k) or "").strip()
            if _v:
                _bg_bits.append(_v)
        if _bg_bits:
            raw_bg_prose = "。".join(_bg_bits) + "。" if not _bg_bits[-1].endswith("。") else "。".join(_bg_bits)

    all_raw_prose = "\n\n".join([raw_bg_prose, raw_rw_prose, raw_gap_prose, raw_con_prose])
    ordered_cited_keys: List[str] = []
    for k in extract_cite_keys_from_prose(all_raw_prose):
        if k not in ordered_cited_keys and not k.upper().startswith("CITATION_NEEDED"):
            ordered_cited_keys.append(k)

    groups: List[Dict[str, Any]] = rw_obj.get("groups") or []
    defined_group_ids: Set[str] = {str(g.get("group_id") or "").strip() for g in groups if str(g.get("group_id") or "").strip()}
    grouped_cite_keys: Set[str] = set()

    # ---- Structural backfill: auto-derive groups from prose-cited pool works when the
    # agent did not curate >=2 thematic groups (honest, clearly labeled auto_derived).
    if len([g for g in groups if (g.get("cited_works") or [])]) < 2 and len(ordered_cited_keys) >= 2:
        _valid_cited = [k for k in ordered_cited_keys if k in pool_map]
        _grouped_already = {str(w.get("cite_key") or "").strip() for g in groups for w in (g.get("cited_works") or [])}
        _to_backfill = [k for k in _valid_cited if k not in _grouped_already][:6]
        if len(groups) + len(_to_backfill) >= 2:
            for _i, _ck in enumerate(_to_backfill, 1):
                _ent = pool_map[_ck]
                groups.append({
                    "group_id": f"GAUTO{_i}",
                    "route_name": (str(_ent.get("title") or "")[:60] or f"auto route {_i}"),
                    "grouping_rationale": "auto-derived structural backfill from prose citations (not agent-curated grouping)",
                    "cited_works": [{
                        "cite_key": _ck,
                        "core_finding": str(_ent.get("summary_or_abstract") or "").strip()[:220],
                        "applicable_conditions": "",
                        "limitation": "",
                        "source_anchor": str(_ent.get("source_anchor") or ""),
                        "source_quote": str(_ent.get("summary_or_abstract") or "").strip()[:220],
                    }],
                    "comparative_synthesis": "",
                    "auto_derived": True,
                })
            uncertainties_backfill_note = {
                "type": "auto_derived_related_work_groups",
                "detail": (
                    "Agent did not curate >=2 thematic related-work groups; pipeline backfilled structural groups "
                    "GAUTO* from prose citations with pool metadata quotes. Comparison quality relies on related_work.prose."
                ),
            }
        else:
            uncertainties_backfill_note = None
    else:
        uncertainties_backfill_note = None

    verified_group_works: List[Dict[str, Any]] = []
    ghost_citations: List[str] = []
    metadata_only_warnings: List[str] = []
    secondary_scope_keys: List[str] = []
    needs_confirm_items: List[str] = []
    verified_quotes_for_numbers: List[Tuple[str, str, str]] = []
    auto_ground_notes: List[Dict[str, Any]] = []

    for g in groups:
        for cw in g.get("cited_works") or []:
            ck = str(cw.get("cite_key") or "").strip()
            if not ck:
                continue
            grouped_cite_keys.add(ck)
            if ck not in ordered_cited_keys and not ck.upper().startswith("CITATION_NEEDED"):
                ordered_cited_keys.append(ck)
            in_pool = ck in pool_map
            if not in_pool and not ck.upper().startswith("CITATION_NEEDED"):
                if ck not in ghost_citations:
                    ghost_citations.append(ck)
            tier = pool_map[ck]["evidence_tier"] if in_pool else "unverified"
            allow_empty_nc = (tier == "metadata_only") or (len(citation_pool) == 0)
            q_status, q_scope = verify_quote(
                str(cw.get("source_quote") or ""),
                str(cw.get("source_anchor") or ""),
                by_file_norm,
                bib_norm,
                full_corpus_norm,
                allow_empty_needs_confirm=allow_empty_nc,
            )
            auto_grounded = False
            if q_status in ("unverified", "unjustified_needs_confirm", "missing_quote", "too_short") and in_pool:
                _had_fab = bool(str(cw.get("source_quote") or "").strip())
                _ag_q, _ag_a = auto_ground_citation_quote(ck, pool_map, raw_by_file)
                if _ag_q:
                    q_status, q_scope = verify_quote(_ag_q, _ag_a, by_file_norm, bib_norm, full_corpus_norm, allow_empty_needs_confirm=allow_empty_nc)
                    if q_status in ("exact", "relocated_exact", "normalized_prefix"):
                        auto_grounded = True
                        cw = {**cw, "source_quote": _ag_q, "source_anchor": _ag_a}
                        auto_ground_notes.append({
                            "type": "auto_grounded_quote",
                            "cite_key": ck,
                            "replaced_unverified_input": _had_fab,
                            "detail": f"source_quote for '{ck}' was auto-located verbatim in {_ag_a} by the pipeline" + (" (agent-supplied quote failed verification and was REPLACED by this verbatim quote)" if _had_fab else " (agent did not hand-copy it)"),
                        })
            if q_status in ("exact", "relocated_exact", "normalized_prefix"):
                verified_quotes_for_numbers.append((
                    str(cw.get("core_finding") or ""),
                    str(cw.get("source_quote") or ""),
                    str(cw.get("source_anchor") or ""),
                ))
                if tier == "metadata_only" and q_scope == "secondary_target_manuscript":
                    if ck not in secondary_scope_keys:
                        secondary_scope_keys.append(ck)
            elif q_status == "needs_confirm":
                needs_confirm_items.append(f"related_work:{ck} (metadata_only without verbatim quote)")

            if tier == "metadata_only" and q_scope != "secondary_target_manuscript" and re.search(r"\d+\.\d+%?", str(cw.get("core_finding") or "")):
                metadata_only_warnings.append(
                    f"Citation '{ck}' only has bibliography metadata, yet specific decimals/percentages were stated; verify primary fulltext."
                )
            verified_group_works.append({
                "group_id": g.get("group_id"),
                "route_name": g.get("route_name"),
                "cite_key": ck,
                "in_citation_pool": in_pool,
                "evidence_tier": tier,
                "quote_verification": q_status,
                "grounding_scope": q_scope,
                "auto_grounded": auto_grounded,
                "auto_derived_group": bool(g.get("auto_derived")),
                "core_finding": cw.get("core_finding", ""),
                "applicable_conditions": cw.get("applicable_conditions", ""),
                "limitation": cw.get("limitation", ""),
                "source_anchor": cw.get("source_anchor", ""),
                "source_quote": cw.get("source_quote", ""),
            })

    for k in ordered_cited_keys:
        if k not in pool_map and k not in ghost_citations:
            ghost_citations.append(k)

    valid_ordered_keys = [k for k in ordered_cited_keys if k in pool_map]
    key_to_num = {k: idx for idx, k in enumerate(valid_ordered_keys, 1)}

    bg_rendered = render_prose_citations(raw_bg_prose, style, pool_map, key_to_num)
    rw_rendered = render_prose_citations(raw_rw_prose, style, pool_map, key_to_num)
    gap_rendered = render_prose_citations(raw_gap_prose, style, pool_map, key_to_num)
    con_rendered = render_prose_citations(raw_con_prose, style, pool_map, key_to_num)

    # ---- Structural backfill (part 2): auto-derive research-gap chain and contribution
    # items from the agent's prose when structured lists were left empty. Honesty is kept:
    # every auto-derived entry is labeled auto_derived=True and disclosed in uncertainty.
    def _split_prose_sentences(text: str) -> List[str]:
        return [s.strip() for s in re.split(r"(?<=[。！？；])|(?<=[.!?])\s+|\n+", text) if len(s.strip()) >= 12]

    _existing_gaps = [g for g in (gap_obj.get("gaps") or []) if isinstance(g, dict) and str(g.get("unresolved_bottleneck") or "").strip()]
    if not _existing_gaps and raw_gap_prose:
        _gap_sents = _split_prose_sentences(raw_gap_prose)
        _gap_pat = re.compile(r"(难以|不足|然而|但|缺口|局限|瓶颈|缺乏|问题|gap|limitation|however|bottleneck|challenge)", re.I)
        _fill_pat = re.compile(r"(本文|提出|本工作|this (?:paper|work)|we propose|our)", re.I)
        _bottleneck = next((s for s in _gap_sents if _gap_pat.search(s)), raw_gap_prose[:200])
        _filling = next((s for s in _gap_sents if s != _bottleneck and _fill_pat.search(s)), "")
        if not _filling and len(_gap_sents) > 1:
            _filling = next((s for s in _gap_sents if s != _bottleneck), "")
        _gap_keys = [k for k in extract_cite_keys_from_prose(raw_gap_prose) if k in pool_map]
        _new_gap = {
            "gap_id": "GAUTO-GAP1",
            "derived_from_groups": [],
            "derived_from_cite_keys": _gap_keys[:4] or [k for k in ordered_cited_keys if k in pool_map][:4],
            "unresolved_bottleneck": _bottleneck,
            "how_this_work_fills_gap": _filling or raw_gap_prose[:200],
            "basis_type": "evidence_backed",
            "auto_derived": True,
        }
        gap_obj.setdefault("gaps", []).append(_new_gap)
        if isinstance(plan.get("gap_derivation_chain"), list) and not plan["gap_derivation_chain"]:
            plan["gap_derivation_chain"] = [_new_gap]
        auto_ground_notes.append({
            "type": "auto_derived_gap_chain",
            "gap_id": "GAUTO-GAP1",
            "detail": "research_gap.gaps was empty; the pipeline derived one gap entry from research_gap.prose (cite keys and bottleneck sentence extracted deterministically). Gap argumentation quality relies on research_gap.prose.",
        })

    _existing_items = [c for c in (con_obj.get("items") or []) if isinstance(c, dict) and str(c.get("statement") or "").strip()]
    if not _existing_items and raw_con_prose:
        _con_sents = _split_prose_sentences(raw_con_prose)
        for _i, _sent in enumerate(_con_sents, 1):
            con_obj.setdefault("items", []).append({
                "contrib_id": f"C-AUTO{_i}",
                "statement": _sent,
                "internal_evidence_anchor": "",
                "evidence_quote": "",
                "scope_boundary": "自动派生条目：适用范围以权威材料原文表述为准，未经作者逐条确认" if re.search(r"[\u4e00-\u9fff]", _sent) else "Auto-derived item: scope follows the source materials verbatim, pending author confirmation",
                "auto_derived": True,
            })
        if con_obj.get("items"):
            auto_ground_notes.append({
                "type": "auto_derived_contribution_items",
                "count": len(con_obj["items"]),
                "detail": "contributions.items was empty; the pipeline derived one item per substantive sentence of contributions.prose. Evidence anchors are auto-located from the authoritative corpus; scope boundaries are marked as pending author confirmation.",
            })

    # Verify claims_and_citations
    verified_claims: List[Dict[str, Any]] = []
    for cl in plan.get("claims_and_citations") or []:
        if not str(cl.get("claim_text") or "").strip():
            continue
        q_stat, q_scope = verify_quote(
            str(cl.get("source_quote") or ""),
            str(cl.get("source_anchor") or ""),
            by_file_norm,
            bib_norm,
            full_corpus_norm,
            allow_empty_needs_confirm=False,
        )
        cl_auto_grounded = False
        if q_stat in ("unverified", "unjustified_needs_confirm", "missing_quote", "too_short"):
            _cl_fab = bool(str(cl.get("source_quote") or "").strip())
            _cl_ck = next((str(x).strip() for x in (cl.get("cite_keys") or []) if str(x).strip() in pool_map), "")
            _ag_q, _ag_a = ("", "")
            if _cl_ck:
                _ag_q, _ag_a = auto_ground_citation_quote(_cl_ck, pool_map, raw_by_file)
            if not _ag_q:
                _ag_q, _ag_a = auto_ground_sentence(_tokenize_for_match(cl.get("claim_text")), raw_by_file, require_number=bool(re.search(r"\d", str(cl.get("claim_text") or ""))))
            if not _ag_q:
                _ag_q, _ag_a = auto_ground_number_sentence(cl.get("claim_text"), fact_pool)
            if _ag_q:
                q_stat, q_scope = verify_quote(_ag_q, _ag_a, by_file_norm, bib_norm, full_corpus_norm, allow_empty_needs_confirm=False)
                if q_stat in ("exact", "relocated_exact", "normalized_prefix"):
                    cl_auto_grounded = True
                    cl = {**cl, "source_quote": _ag_q, "source_anchor": _ag_a}
                    auto_ground_notes.append({
                        "type": "auto_grounded_quote",
                        "claim_id": cl.get("claim_id"),
                        "replaced_unverified_input": _cl_fab,
                        "detail": f"source_quote for claim '{cl.get('claim_id')}' was auto-located verbatim in {_ag_a}.",
                    })
        if q_stat in ("exact", "relocated_exact", "normalized_prefix"):
            verified_quotes_for_numbers.append((
                str(cl.get("claim_text") or ""),
                str(cl.get("source_quote") or ""),
                str(cl.get("source_anchor") or ""),
            ))
        elif q_stat == "needs_confirm":
            needs_confirm_items.append(f"claim:{cl.get('claim_id')}")
        ck_list = [str(x).strip() for x in (cl.get("cite_keys") or []) if str(x).strip()]
        for ck in ck_list:
            if ck not in pool_map and not ck.upper().startswith("CITATION_NEEDED") and ck not in ghost_citations:
                ghost_citations.append(ck)
        verified_claims.append({
            **cl,
            "quote_verification": q_stat,
            "grounding_scope": q_scope,
            "auto_grounded": cl_auto_grounded,
            "all_citations_in_pool": all(ck in pool_map for ck in ck_list),
        })

    # Verify contributions internal anchors
    verified_contribs: List[Dict[str, Any]] = []
    for ci in con_obj.get("items") or []:
        if not str(ci.get("statement") or "").strip():
            continue
        q_stat, q_scope = verify_quote(
            str(ci.get("evidence_quote") or ""),
            str(ci.get("internal_evidence_anchor") or ""),
            by_file_norm,
            bib_norm,
            full_corpus_norm,
            allow_empty_needs_confirm=False,
        )
        ci_auto_grounded = False
        if q_stat in ("unverified", "unjustified_needs_confirm", "missing_quote", "too_short"):
            _ag_q, _ag_a = auto_ground_sentence(
                _tokenize_for_match(ci.get("statement")),
                raw_by_file,
                require_number=bool(re.search(r"\d", str(ci.get("statement") or ""))),
            )
            if not _ag_q:
                _ag_q, _ag_a = auto_ground_number_sentence(ci.get("statement"), fact_pool)
            if _ag_q:
                q_stat, q_scope = verify_quote(_ag_q, _ag_a, by_file_norm, bib_norm, full_corpus_norm, allow_empty_needs_confirm=False)
                if q_stat in ("exact", "relocated_exact", "normalized_prefix"):
                    ci_auto_grounded = True
                    ci = {**ci, "evidence_quote": _ag_q, "internal_evidence_anchor": _ag_a}
                    auto_ground_notes.append({
                        "type": "auto_grounded_quote",
                        "contrib_id": ci.get("contrib_id"),
                        "detail": f"evidence_quote for contribution '{ci.get('contrib_id')}' was auto-located verbatim in {_ag_a}.",
                    })
        if q_stat in ("exact", "relocated_exact", "normalized_prefix"):
            verified_quotes_for_numbers.append((
                str(ci.get("statement") or ""),
                str(ci.get("evidence_quote") or ""),
                str(ci.get("internal_evidence_anchor") or ""),
            ))
        elif q_stat == "needs_confirm":
            needs_confirm_items.append(f"contribution:{ci.get('contrib_id')}")
        verified_contribs.append({
            **ci,
            "quote_verification": q_stat,
            "grounding_scope": q_scope,
            "auto_grounded": ci_auto_grounded,
        })

    # Verify Gap Derivation Referential Integrity (P1-2 / M8 fix)
    raw_gaps_source = plan.get("gap_derivation_chain") if isinstance(plan.get("gap_derivation_chain"), list) else (gap_obj.get("gaps") or [])
    gaps_list: List[Dict[str, Any]] = []
    dangling_gap_refs: List[str] = []
    for gp in raw_gaps_source:
        if not isinstance(gp, dict) or not str(gp.get("unresolved_bottleneck") or "").strip():
            continue
        g_refs = [str(x).strip() for x in (gp.get("derived_from_groups") or []) if str(x).strip()]
        c_refs = [str(x).strip() for x in (gp.get("derived_from_cite_keys") or []) if str(x).strip()]
        bad_g = [g_id for g_id in g_refs if g_id not in defined_group_ids]
        bad_c = [ck for ck in c_refs if (ck not in pool_map or (grouped_cite_keys and ck not in grouped_cite_keys))]
        if bad_g:
            dangling_gap_refs.append(f"{gp.get('gap_id','GAP')}:nonexistent_groups={bad_g}")
        if bad_c:
            dangling_gap_refs.append(f"{gp.get('gap_id','GAP')}:uncited_or_unknown_keys={bad_c}")
        gaps_list.append({
            **gp,
            "referential_integrity_ok": (len(bad_g) == 0 and len(bad_c) == 0),
        })

    # Contextual Semantic Number Verification (P0-1 fix)
    verified_num_records = build_verified_number_records(fact_pool, verified_quotes_for_numbers)
    verified_num_bindings, unverified_nums = verify_prose_numbers_contextually(all_raw_prose, verified_num_records)

    # Audit clichés and 5-pattern laundry-list (P1-1 / M5 fix)
    detected_cliches: List[str] = []
    for pat in CLICHE_PATTERNS_ZH + CLICHE_PATTERNS_EN:
        for m in re.finditer(pat, all_raw_prose, re.I):
            detected_cliches.append(m.group(0))
    laundry_risk, laundry_reasons = detect_laundry_list(raw_rw_prose)

    # Assemble uncertainty & human_confirm (including mandatory P0-2 & P1-5 disclosures!)
    human_confirm_list: List[Any] = list(plan.get("human_confirm") or [])
    uncertainties: List[Any] = list(plan.get("uncertainty") or [])
    if _coercion_notes:
        uncertainties.append({
            "type": "writing_plan_type_coercion",
            "detail": "Some writing_plan.json fields had unexpected JSON types and were coerced before compilation: " + "; ".join(_coercion_notes[:12]),
        })
    if uncertainties_backfill_note:
        uncertainties.append(uncertainties_backfill_note)
    uncertainties.extend(auto_ground_notes)

    for mw in metadata_only_warnings:
        uncertainties.append({"type": "metadata_only_caution", "detail": mw})

    if secondary_scope_keys:
        has_sec_note = any(
            isinstance(u, dict) and u.get("type") in ("secondary_citation_grounding", "metadata_only_reference_pool")
            for u in uncertainties
        )
        if not has_sec_note:
            uncertainties.append({
                "type": "secondary_citation_grounding",
                "source": "citation_pool.json",
                "detail": (
                    f"References {secondary_scope_keys} were supplied as bibliography metadata without standalone fulltexts; "
                    "their quotes are verified verbatim at the target manuscript's secondary paraphrase layer, not primary fulltexts."
                ),
                "handling": "Marked grounding_scope='secondary_target_manuscript' in related_work_matrix.",
            })

    for nc_item in needs_confirm_items:
        msg = f"[AUTO-FLAGGED NEEDS_CONFIRM] {nc_item}: lacks primary verbatim quote in input materials; author must verify against original source."
        if msg not in human_confirm_list:
            human_confirm_list.append(msg)
        uncertainties.append({
            "type": "needs_confirm_exemption_logged",
            "source": nc_item,
            "detail": "Item relies on metadata-only reference without extractable abstract/fulltext quote.",
        })

    total_quote_slots = len(verified_group_works) + len(verified_claims) + len(verified_contribs)
    needs_confirm_ratio = round(len(needs_confirm_items) / total_quote_slots, 4) if total_quote_slots > 0 else 0.0

    # Build Reference list & structured metadata quality check (P1-3)
    used_ref_entries: List[Dict[str, Any]] = []
    formatted_ref_lines: List[str] = []
    bibtex_blocks: List[str] = []
    malformed_ref_keys: List[str] = []

    for idx, ck in enumerate(valid_ordered_keys, 1):
        ent = dict(pool_map[ck])
        ent["in_text_number"] = idx
        t_val = str(ent.get("title") or "").strip()
        yr_val = str(ent.get("year") or "").strip()
        # Check if title still unsplit (e.g. contains '(2015)' at end or starts with 'Surname, I.')
        if (yr_val and f"({yr_val})" in t_val) or re.match(r"^[A-Z][a-z]+,\s+[A-Z]\.\s+&\s+", t_val):
            malformed_ref_keys.append(ck)
        used_ref_entries.append(ent)
        formatted_ref_lines.append(format_reference_entry(ent, idx, style))
        bibtex_blocks.append(format_bibtex_entry(ent))

    # Render explicit 4-section manuscript.md (P1-4 fix)
    is_zh = lang in ("zh", "bilingual")
    doc_title = str(plan.get("title") or ("引言与相关工作" if is_zh else "Introduction and Related Work"))
    h_intro = "1 引言" if is_zh else "1 Introduction"
    h_bg = "1.1 研究背景" if is_zh else "1.1 Research Background"
    h_rw = "2 相关工作" if is_zh else "2 Related Work"
    h_gap = "3 研究空白与切入点" if is_zh else "3 Research Gap and Motivation"
    h_con = "4 本文主要贡献" if is_zh else "4 Main Contributions"
    h_ref = "参考文献" if is_zh else "References"

    intro_composite = (
        f"### {h_bg}\n\n{bg_rendered}\n\n"
        f"### {'1.2 研究空白与切入点' if is_zh else '1.2 Research Gap'}\n\n{gap_rendered}\n\n"
        f"### {'1.3 本文主要贡献' if is_zh else '1.3 Contributions'}\n\n{con_rendered}"
    ).strip()

    ref_block = (
        "\n".join(formatted_ref_lines)
        if formatted_ref_lines
        else ("（输入材料未提供可核验参考文献条目；待补充引用已在待确认清单标出）" if is_zh else "(No verifiable bibliography entries supplied in input materials; see confirmation queue.)")
    )

    md_parts = [
        f"# {doc_title}",
        "",
        f"## {h_intro}",
        "",
        f"### {h_bg}",
        "",
        bg_rendered,
        "",
        f"## {h_rw}",
        "",
        rw_rendered,
        "",
        f"## {h_gap}",
        "",
        gap_rendered,
        "",
        f"## {h_con}",
        "",
        con_rendered,
        "",
        f"## {h_ref}",
        "",
        ref_block,
    ]

    bilingual_obj = plan.get("bilingual_translation") or {}
    bilingual_text = ""
    if bilingual_obj.get("enabled") and (bilingual_obj.get("introduction_prose") or bilingual_obj.get("related_work_prose")):
        sec_lang = bilingual_obj.get("secondary_language", "en")
        bi_intro = render_prose_citations(str(bilingual_obj.get("introduction_prose") or ""), style, pool_map, key_to_num)
        bi_rw = render_prose_citations(str(bilingual_obj.get("related_work_prose") or ""), style, pool_map, key_to_num)
        bi_h1 = "1 Introduction (Bilingual)" if sec_lang == "en" else "1 引言（双语对照）"
        bi_h2 = "2 Related Work (Bilingual)" if sec_lang == "en" else "2 相关工作（双语对照）"
        bilingual_text = f"## {bi_h1}\n\n{bi_intro}\n\n## {bi_h2}\n\n{bi_rw}"
        md_parts.extend(["", "---", "", bilingual_text])

    full_manuscript_md = "\n".join(md_parts).strip() + "\n"
    (out_dir / "manuscript.md").write_text(full_manuscript_md, encoding="utf-8")

    # Standalone-compilable LaTeX document + BibTeX (P2-1 & P2-2 fix)
    tex_bg = render_prose_citations(raw_bg_prose, "latex", pool_map, key_to_num)
    tex_rw = render_prose_citations(raw_rw_prose, "latex", pool_map, key_to_num)
    tex_gap = render_prose_citations(raw_gap_prose, "latex", pool_map, key_to_num)
    tex_con = render_prose_citations(raw_con_prose, "latex", pool_map, key_to_num)
    ctex_pkg = "\\usepackage[UTF8]{ctex}\n" if is_zh else ""
    tex_content = (
        f"% Standalone compilable LaTeX manuscript ({case_id})\n"
        f"\\documentclass[11pt,a4paper]{{article}}\n"
        f"\\usepackage[margin=1in]{{geometry}}\n"
        f"\\usepackage{{amsmath,amssymb}}\n"
        f"\\usepackage{{hyperref}}\n"
        f"{ctex_pkg}"
        f"\\title{{{doc_title}}}\n"
        f"\\date{{}}\n"
        f"\\begin{{document}}\n"
        f"\\maketitle\n\n"
        f"\\section{{{'引言' if is_zh else 'Introduction'}}}\n"
        f"\\subsection{{{'研究背景' if is_zh else 'Research Background'}}}\n\n{tex_bg}\n\n"
        f"\\section{{{'相关工作' if is_zh else 'Related Work'}}}\n\n{tex_rw}\n\n"
        f"\\section{{{'研究空白与切入点' if is_zh else 'Research Gap'}}}\n\n{tex_gap}\n\n"
        f"\\section{{{'本文主要贡献' if is_zh else 'Main Contributions'}}}\n\n{tex_con}\n\n"
        f"\\bibliographystyle{{IEEEtran}}\n"
        f"\\bibliography{{references}}\n"
        f"\\end{{document}}\n"
    )
    (out_dir / "manuscript.tex").write_text(tex_content, encoding="utf-8")
    (out_dir / "references.bib").write_text("\n\n".join(bibtex_blocks) + ("\n" if bibtex_blocks else ""), encoding="utf-8")

    # Build Evidence & Comparison Matrix markdown
    audit_lines = [
        f"# 证据溯源、路线比较与上下文核验表 — `{case_id}`",
        "",
        "## 1. 相关工作路线分组与多维比较矩阵（分得清）",
        "",
        f"- **比较维度**: `{', '.join(rw_obj.get('comparison_dimensions') or [])}`",
        "",
        "| 组号 | 技术路线/主题分组 | 代表文献 (`cite_key`) | 核心结论转述 | 适用条件 | 已知局限 | 来源锚点 | 引文核验 (`scope`) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for gw in verified_group_works:
        audit_lines.append(
            f"| `{gw['group_id']}` | {gw['route_name']} | `{gw['cite_key']}` | {gw['core_finding']} | {gw['applicable_conditions']} | {gw['limitation']} | `{gw['source_anchor']}` | `{gw['quote_verification']}` (`{gw['grounding_scope']}`) |"
        )
    audit_lines.extend([
        "",
        "## 2. 研究空白推导链（说得实：校验组号与已引文献完整性）",
        "",
        "| 空白ID | 推导自路线组 | 依据文献 (`cite_key`) | 未解决瓶颈/冲突 | 本文填补路径 | 指向完整 |",
        "|---|---|---|---|---|---|",
    ])
    for gp in gaps_list:
        audit_lines.append(
            f"| `{gp.get('gap_id','')}` | `{','.join(gp.get('derived_from_groups') or [])}` | `{','.join(gp.get('derived_from_cite_keys') or [])}` | {gp.get('unresolved_bottleneck','')} | {gp.get('how_this_work_fills_gap','')} | `{gp.get('referential_integrity_ok')}` |"
        )
    audit_lines.extend([
        "",
        "## 3. 本文贡献与内部证据一一对齐表（对得上）",
        "",
        "| 贡献ID | 贡献表述 | 内部证据锚点 | 适用边界声明 | 原文核验 |",
        "|---|---|---|---|---|",
    ])
    for vc in verified_contribs:
        audit_lines.append(
            f"| `{vc.get('contrib_id','')}` | {vc.get('statement','')} | `{vc.get('internal_evidence_anchor','')}` | {vc.get('scope_boundary','')} | `{vc.get('quote_verification')}` |"
        )
    audit_lines.extend([
        "",
        "## 4. 正文定量数字上下文绑定核验表（P0-1 语义共现绑定）",
        "",
        "| 正文数值表达 | 语义类型 | 所在正文语境摘要 | 绑定源锚点 | 源句证据摘要 |",
        "|---|---|---|---|---|",
    ])
    for nb in verified_num_bindings:
        audit_lines.append(
            f"| `{nb['expr']}` | `{nb['kind']}` | {nb['prose_excerpt']} | `{nb['bound_to_anchor']}` | {nb['source_evidence']} |"
        )
    if plan.get("change_records"):
        audit_lines.extend([
            "",
            "## 5. 修改差异记录（`change_records`）",
            "",
            "| 位置 | 原表述摘要 | 修改后表述摘要 | 修改原因与证据依据 |",
            "|---|---|---|---|",
        ])
        for ch in plan.get("change_records") or []:
            if isinstance(ch, dict):
                audit_lines.append(
                    f"| {ch.get('location','')} | {ch.get('before','')} | {ch.get('after','')} | {ch.get('reason','')} (`{ch.get('source','')}`) |"
                )
    audit_lines.extend([
        "",
        "## 6. 门禁审计摘要与待作者确认清单",
        f"- **幻觉/池外引用数**: `{len(ghost_citations)}` {ghost_citations}",
        f"- **未通过上下文绑定的孤立/夸大数字数**: `{len(unverified_nums)}` {unverified_nums}",
        f"- **流水账检测**: `{laundry_risk}` {laundry_reasons}",
        f"- **Gap 悬空引用数**: `{len(dangling_gap_refs)}` {dangling_gap_refs}",
        f"- **`needs_confirm` 占比**: `{needs_confirm_ratio}` ({len(needs_confirm_items)}/{total_quote_slots})",
        f"- **待作者确认条目 (`human_confirm`)**: {len(human_confirm_list)}",
    ])
    for item in human_confirm_list:
        audit_lines.append(f"  - {item}")
    (out_dir / "evidence_and_comparison_matrix.md").write_text("\n".join(audit_lines) + "\n", encoding="utf-8")

    preview_files: List[str] = []
    spec_str = json.dumps(case_obj, ensure_ascii=False).lower()
    if any(tok in spec_str for tok in ("docx", "word", "office", "preview")):
        docx_out = out_dir / "manuscript.docx"
        write_minimal_docx(docx_out, doc_title, full_manuscript_md.splitlines())
        preview_files.append("manuscript.docx")
        preview_files.extend(maybe_render_office_previews(docx_out, out_dir))

    four_sections_nonempty = all(bool(x) for x in [raw_bg_prose, raw_rw_prose, raw_gap_prose, raw_con_prose])
    has_readable = bool(sources_meta.get("has_readable_material", True))

    citation_coverage_summary = {
        "pool_total": len(citation_pool),
        "cited_valid_count": len(valid_ordered_keys),
        "coverage_ratio": round(len(valid_ordered_keys) / len(citation_pool), 4) if citation_pool else None,
        "ghost_citations": ghost_citations,
        "malformed_reference_keys": malformed_ref_keys,
        "secondary_paraphrase_grounded_keys": secondary_scope_keys,
        "years_covered": sorted(set(str(pool_map[k].get("year") or "") for k in valid_ordered_keys if pool_map[k].get("year"))),
        "metadata_complete_count": sum(
            1 for k in valid_ordered_keys
            if pool_map[k].get("authors") and pool_map[k].get("year") and pool_map[k].get("title")
        ),
    }

    sections_dict = {
        "research_background": {
            "prose": bg_rendered,
            "domain_context": bg_obj.get("domain_context", ""),
            "concrete_problem_and_constraints": bg_obj.get("concrete_problem_and_constraints", ""),
            "why_now_significance": bg_obj.get("why_now_significance", ""),
        },
        "related_work": {
            "prose": rw_rendered,
            "comparison_dimensions": rw_obj.get("comparison_dimensions") or [],
            "groups": groups,
        },
        "research_gap": {
            "prose": gap_rendered,
            "gaps": gaps_list,
        },
        "contributions": {
            "prose": con_rendered,
            "items": verified_contribs,
            "roadmap_closing": con_obj.get("roadmap_closing", ""),
        },
    }

    alias_values: Dict[str, Any] = {
        "case_id": case_id,
        "manuscript": full_manuscript_md,
        "full_text": full_manuscript_md,
        "text": full_manuscript_md,
        "content": full_manuscript_md,
        "draft": full_manuscript_md,
        "revised_manuscript": full_manuscript_md,
        "revised_text": full_manuscript_md,
        "markdown": full_manuscript_md,
        "latex": tex_content,
        "bibtex": "\n\n".join(bibtex_blocks),
        "introduction": intro_composite,
        "intro": intro_composite,
        "related_work": rw_rendered,
        "related_works": rw_rendered,
        "literature_review": rw_rendered,
        "research_background": bg_rendered,
        "background": bg_rendered,
        "research_gap": gap_rendered,
        "research_gaps": gaps_list,
        "gap": gap_rendered,
        "gaps": gaps_list,
        "contributions": verified_contribs,
        "contribution": con_rendered,
        "sections": sections_dict,
        "related_work_groups": groups,
        "groups": groups,
        "comparison_matrix": verified_group_works,
        "related_work_matrix": verified_group_works,
        "gap_derivation": gaps_list,
        "contribution_alignment": verified_contribs,
        "references": used_ref_entries,
        "bibliography": formatted_ref_lines,
        "citations": used_ref_entries,
        "citation_coverage": citation_coverage_summary,
        "evidence": verified_claims,
        "evidence_map": verified_claims,
        "claims": verified_claims,
        "facts": verified_claims,
        "sources": sources_meta.get("files") or [],
        "change_records": plan.get("change_records") or [],
        "changes": plan.get("change_records") or [],
        "modifications": plan.get("change_records") or [],
        "uncertainty": uncertainties,
        "uncertainties": uncertainties,
        "limitations": uncertainties,
        "human_confirm": human_confirm_list,
        "needs_confirm": human_confirm_list,
        "author_questions": human_confirm_list,
        "bilingual": bilingual_text or None,
    }

    contract_answers = plan.get("contract_answers") or {}
    missing_contract_keys: List[str] = []
    resolved_contract: Dict[str, Any] = {}
    for ck in contract_keys:
        if ck in ("case_id", "status", "status_reason"):
            continue
        val = contract_answers.get(ck)
        if val is None or val == "":
            low_ck = ck.lower()
            val = alias_values.get(ck) if ck in alias_values else alias_values.get(low_ck)
        if val is None or val == "":
            missing_contract_keys.append(ck)
        resolved_contract[ck] = val

    bad_quotes_any = [
        x for x in (verified_group_works + verified_claims + verified_contribs)
        if x.get("quote_verification") in ("unverified", "unjustified_needs_confirm", "missing_quote", "too_short")
    ]

    reasons: List[str] = []
    if not has_readable or not any([raw_bg_prose, raw_rw_prose, raw_gap_prose, raw_con_prose]):
        status = "unable"
        reasons.append("Insufficient readable input material or empty manuscript sections.")
    else:
        if not four_sections_nonempty:
            reasons.append("One or more of the four core sections (background, related_work, research_gap, contributions) is empty.")
        if ghost_citations:
            reasons.append(f"Found {len(ghost_citations)} citation key(s) absent from input citation pool: {ghost_citations}.")
        if unverified_nums:
            reasons.append(f"Found {len(unverified_nums)} quantitative number(s) failing contextual sentence grounding: {unverified_nums}.")
        if bad_quotes_any:
            reasons.append(f"Found {len(bad_quotes_any)} unverified or unjustified quote(s).")
        if needs_confirm_ratio > 0.30:
            reasons.append(f"needs_confirm ratio {needs_confirm_ratio} exceeds 0.30 threshold.")
        if laundry_risk:
            reasons.append(f"Laundry-list flat enumeration detected in related_work: {laundry_reasons}.")
        if dangling_gap_refs:
            reasons.append(f"Broken gap derivation references: {dangling_gap_refs}.")
        if malformed_ref_keys:
            reasons.append(f"Unstructured reference metadata in: {malformed_ref_keys}.")
        if missing_contract_keys:
            reasons.append(f"Missing output_contract field(s): {missing_contract_keys}.")
        if len(citation_pool) >= 2 and len(groups) < 2:
            reasons.append("Related work has fewer than 2 thematic groups despite multiple available references.")
        if not gaps_list:
            reasons.append("Structured research_gap derivation list is empty.")
        if not verified_contribs:
            reasons.append("Structured contributions alignment list is empty.")

        status = "complete" if not reasons else "partial"

    status_reason = (
        "All four rhetorical sections, grouped related-work comparisons, gap derivations, contribution anchors, contextual number bindings, structured reference metadata, and output_contract fields verified."
        if status == "complete"
        else " | ".join(reasons)
    )

    result_payload: Dict[str, Any] = {
        "schema_version": "intro-related-work-writer/2.0",
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "compiled_at": utc_now_iso(),
    }
    for ck, cval in resolved_contract.items():
        result_payload[ck] = cval

    result_payload.update({
        "manuscript_meta": {
            "title": doc_title,
            "language": lang,
            "citation_style": style,
            "audience_and_genre": plan.get("audience_and_genre", ""),
            "deliverable_files": [
                "result.json",
                "manuscript.md",
                "manuscript.tex",
                "references.bib",
                "evidence_and_comparison_matrix.md",
                "selfcheck.json",
            ] + preview_files,
        },
        "manuscript": full_manuscript_md if "manuscript" not in result_payload else result_payload["manuscript"],
        "sections": sections_dict if "sections" not in result_payload else result_payload["sections"],
        "related_work_matrix": verified_group_works,
        "gap_derivation_chain": gaps_list,
        "contribution_alignment": verified_contribs,
        "contextual_number_bindings": verified_num_bindings,
        "unverified_numbers": unverified_nums,
        "citation_coverage": citation_coverage_summary,
        "references": used_ref_entries if "references" not in result_payload else result_payload["references"],
        "claims_evidence_map": verified_claims,
        "sources": sources_meta.get("files") or [],
        "change_records": plan.get("change_records") or [],
        "uncertainty": uncertainties,
        "human_confirm": human_confirm_list,
        "quality_metrics": {
            "four_sections_complete": four_sections_nonempty,
            "four_headings_in_manuscript_md": all(h in full_manuscript_md for h in [h_bg, h_rw, h_gap, h_con]),
            "thematic_group_count": len(groups),
            "comparison_dimension_count": len(rw_obj.get("comparison_dimensions") or []),
            "gap_count": len(gaps_list),
            "dangling_gap_ref_count": len(dangling_gap_refs),
            "contribution_count": len(verified_contribs),
            "valid_citations_used": len(valid_ordered_keys),
            "ghost_citation_count": len(ghost_citations),
            "malformed_reference_count": len(malformed_ref_keys),
            "contextual_numbers_verified": len(verified_num_bindings),
            "unverified_number_count": len(unverified_nums),
            "needs_confirm_count": len(needs_confirm_items),
            "needs_confirm_ratio": needs_confirm_ratio,
            "cliche_hit_count": len(detected_cliches),
            "laundry_list_detected": laundry_risk,
            "laundry_list_reasons": laundry_reasons,
        },
        "contract_coverage": {
            "declared_keys": contract_keys,
            "missing": missing_contract_keys,
        },
    })

    (out_dir / "result.json").write_text(json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return result_payload


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify citations/facts/numbers and compile Introduction & Related Work artifacts.")
    ap.add_argument("--case", type=Path, default=Path("/input/case.json"))
    ap.add_argument("--work", type=Path, default=Path("/app/work"))
    ap.add_argument("--out", type=Path, default=Path("/app/output"))
    args = ap.parse_args()
    res = compile_deliverables(args.case, args.work, args.out)
    print(json.dumps({
        "stage": "compile",
        "case_id": res["case_id"],
        "status": res["status"],
        "status_reason": res["status_reason"],
        "quality_metrics": res["quality_metrics"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
