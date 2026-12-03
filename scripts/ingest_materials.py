#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic material scanner, PDF/Office/Bib extractor, and early-save bootstrapper (v2.0).

Upgrades in v2.0:
  1. Contextual Number Occurrences: replaces bare token pool with sentence-anchored
     occurrences `{raw, norm_values, kind, sentence, keywords, source_anchor}` including
     English/Chinese word-multiplier mapping (twofold/three times <-> 2x/3x) and filtering
     axis-tick / DOI / postal-code noise.
  2. Multi-Style Plain Reference Parser: splits Nature/Science, APA, IEEE, and GB/T 7714
     numbered references into structured `authors`, `title`, `venue`, `volume`, `pages`,
     `year`, `doi`, and clean academic `cite_key` (e.g. `artis2015biology`).
  3. 5-Pattern Chinese/English Laundry-List Detector (`detect_laundry_list`).
"""
import sys
sys.dont_write_bytecode = True

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


CLICHE_PATTERNS_ZH = [
    r"近年来.{0,14}(?:受到|引起|得到).{0,12}(?:广泛|极大|越来越多|高度).{0,6}关注",
    r"随着.{0,18}(?:飞速发展|迅猛发展|不断进步|日新月异)",
    r"具有(?:极其|十分|非常)重要的(?:理论|现实|实际|学术)(?:和|与)?(?:理论|现实|实际|应用)?意义",
    r"研究尚处于起步阶段",
]

CLICHE_PATTERNS_EN = [
    r"\bhas\s+(?:attracted|received|garnered)\s+(?:wide|great|increasing|significant|much|considerable)\s+attention\s+in\s+recent\s+years\b",
    r"\bwith\s+the\s+rapid\s+(?:development|advancement|growth)\s+of\b",
    r"\bplays?\s+an?\s+(?:increasingly\s+)?(?:important|crucial|vital|pivotal)\s+role\s+in\s+many\s+fields\b",
]

ACTION_VERB_ZH = r"(?:提出|设计|研究|采用|引入|探索|构建|开发|建立|利用|通过|针对)了?"
ACTION_VERB_EN = r"(?:proposed|introduced|developed|presented|studied|explored|designed|investigated|formulated)"

STOPWORDS_EN = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has",
    "had", "not", "but", "can", "into", "than", "our", "their", "its", "via", "under", "over",
    "more", "most", "less", "high", "low", "higher", "lower", "using", "used", "based", "show",
    "shown", "shows", "study", "paper", "method", "model", "approach", "results", "data",
}

WORD_MULTIPLIERS = [
    (re.compile(r"\b(?:two[-\s]?fold|twice|two\s+times)\b", re.I), "2"),
    (re.compile(r"\b(?:three[-\s]?fold|three\s+times)\b", re.I), "3"),
    (re.compile(r"\b(?:four[-\s]?fold|four\s+times)\b", re.I), "4"),
    (re.compile(r"\b(?:five[-\s]?fold|five\s+times)\b", re.I), "5"),
    (re.compile(r"\b(?:ten[-\s]?fold|ten\s+times)\b", re.I), "10"),
    (re.compile(r"(?:两倍|二倍)"), "2"),
    (re.compile(r"三倍"), "3"),
    (re.compile(r"四倍"), "4"),
    (re.compile(r"五倍"), "5"),
    (re.compile(r"十倍"), "10"),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_slug(rel_path: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", rel_path.replace("\\", "/"))
    return s.strip("_")[:120] or "doc"


def detect_laundry_list(text: str) -> Tuple[bool, List[str]]:
    """Detect repetitive single-paper summary concatenation across 5+ ZH/EN patterns."""
    if not text or not text.strip():
        return False, []
    reasons: List[str] = []

    # Split into sentences (Chinese 。；！？ or English . followed by space/newline)
    norm = re.sub(r"\s+", " ", text.strip())
    sents = [
        s.strip()
        for s in re.split(r"(?:[。；！？]+|\.(?=\s+(?:[\[\(@A-Z\u4e00-\u9fff]|\\cite))|\n+)", norm)
        if len(s.strip()) >= 6
    ]

    # Comparative connectors that indicate genuine cross-work synthesis rather than flat listing
    comparative_markers = re.compile(
        r"(?:相比|相较|不同于|与之不同|然而|但|而|尽管|虽然|受限于|取舍|对比|两类|第一类|第二类|一方面|另一方面|"
        r"whereas|while|however|in\s+contrast|unlike|conversely|on\s+the\s+other\s+hand|trade-?off|both|neither)",
        re.I,
    )

    # Opener patterns for single-work flat enumeration
    opener_cite_bracket = re.compile(
        rf"^(?:文献\s*)?(?:\[\d+(?:\s*[-,–]\s*\d+)*\]|\[@[^\]]+\]|\\cite\w*\{{[^}}]+\}})\s*{ACTION_VERB_ZH}"
    )
    opener_zh_author = re.compile(
        rf"^(?:[\u4e00-\u9fff]{{2,4}}(?:等人|等)|[A-Z][A-Za-z'\-]+(?:\s+et\s+al\.)?(?:等人|等)?)"
        rf"(?:\s*(?:\[\d+\]|\[@[^\]]+\]|\(\d{{4}}\)))?\s*{ACTION_VERB_ZH}"
    )
    opener_en_author = re.compile(
        rf"^(?:[A-Z][A-Za-z'\-]+(?:\s+et\s+al\.|\s+and\s+[A-Z][A-Za-z'\-]+)?|\[\d+\]|\[@[^\]]+\])"
        rf"(?:\s*\(\d{{4}}\)|\s*\[\d+\]|\s*\[@[^\]]+\])?\s+{ACTION_VERB_EN}\b",
        re.I,
    )
    opener_generic_work = re.compile(
        rf"^(?:前人|早期(?:工作|研究)|已有(?:工作|研究)|另一项(?:工作|研究)|此外[，,]?(?:还有|部分)?(?:工作|研究)?|"
        rf"还有(?:学者|研究|工作)|随后(?:的研究|的工作)?|Prior\s+(?:work|studies)|Another\s+(?:study|work|line)|Other\s+(?:studies|researchers))"
        rf"[^，。,.]{{0,12}}(?:{ACTION_VERB_ZH}|{ACTION_VERB_EN})",
        re.I,
    )

    streak = 0
    matched_samples: List[str] = []
    for st in sents:
        is_flat_item = (
            bool(opener_cite_bracket.search(st))
            or bool(opener_zh_author.search(st))
            or bool(opener_en_author.search(st))
            or bool(opener_generic_work.search(st))
        )
        has_comp = bool(comparative_markers.search(st))
        if is_flat_item and not has_comp:
            streak += 1
            matched_samples.append(st[:45])
            if streak >= 3:
                reasons.append(f"3+ consecutive single-work summary sentences without comparative synthesis: {matched_samples[-3:]}")
                break
        else:
            streak = 0
            matched_samples = []

    return len(reasons) > 0, reasons


def extract_content_keywords(sentence: str) -> List[str]:
    """Extract informative ASCII terms and 2-char CJK bigrams for contextual grounding."""
    s = unicodedata.normalize("NFKC", sentence)
    # Remove citation tags and pure numbers
    s = re.sub(r"\[@[^\]]+\]|\\cite\w*\{[^}]+\}|\[\d+(?:\s*[-,–]\s*\d+)*\]", " ", s)
    kws: Set[str] = set()
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9_\-α-ωΑ-Ω+/]{1,24}", s):
        w = m.group(0).lower().strip("-_+/")
        if len(w) >= 2 and w not in STOPWORDS_EN and not w.isdigit():
            kws.add(w)
    # Extract CJK 2-grams excluding common function chars
    cjk_stop = set("的了在是和与及或对将把被由从向到于为以而但且则若虽因所这那其各每更最很较并又也还只都已未可")
    for run in re.findall(r"[\u4e00-\u9fff]{2,12}", s):
        filtered = "".join(ch for ch in run if ch not in cjk_stop)
        for i in range(len(filtered) - 1):
            kws.add(filtered[i:i + 2])
    return sorted(kws)[:25]


def classify_number_kind(raw_match: str, surrounding: str) -> str:
    low_m = raw_match.lower()
    low_s = surrounding.lower()
    if "%" in low_m or "percent" in low_s or "百分点" in low_s:
        return "percent"
    if any(tok in low_m for tok in ("倍", "fold", "times")) or re.search(
        r"(?:\d+(?:\.\d+)?\s*(?:倍|[x×]\b|-?fold\b|\s+times\b))", low_s
    ):
        return "multiplier"
    return "quantity"


def normalize_number_tokens(text: str) -> Set[str]:
    """Normalize single numeric expression into canonical numeric string forms."""
    tokens: Set[str] = set()
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", cleaned)
    for pat, val_str in WORD_MULTIPLIERS:
        if pat.search(cleaned):
            tokens.add(val_str)
    for m in re.finditer(r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?)\s*(%|万|亿|million|billion|thousand|k\b|M\b)?", cleaned, re.IGNORECASE):
        num_str = m.group(1).lstrip("+")
        # Filter obvious concatenate axis-tick artifacts like 103104105 (>7 digits without decimal/unit)
        if "." not in num_str and len(num_str.lstrip("-")) >= 7 and not m.group(2):
            continue
        unit = (m.group(2) or "").lower()
        tokens.add(num_str)
        try:
            val = float(num_str)
            if val == int(val):
                tokens.add(str(int(val)))
            tokens.add(f"{val:.4g}")
            if unit == "万":
                tokens.add(str(int(val * 10000)) if (val * 10000).is_integer() else f"{val * 10000:g}")
            elif unit in ("million", "m"):
                tokens.add(str(int(val * 1_000_000)) if (val * 1_000_000).is_integer() else f"{val * 1_000_000:g}")
            elif unit in ("thousand", "k"):
                tokens.add(str(int(val * 1000)) if (val * 1000).is_integer() else f"{val * 1000:g}")
        except ValueError:
            pass
    return tokens


def extract_contextual_numbers(text: str, source_rel: str) -> List[Dict[str, Any]]:
    """Extract sentence-anchored quantitative numbers (including word multipliers)."""
    occurrences: List[Dict[str, Any]] = []
    norm_text = unicodedata.normalize("NFKC", text)
    # Track current page or line anchor
    cur_anchor = source_rel
    # Split roughly into paragraphs/lines first to track [p.N] or [0001]
    buffer_lines: List[Tuple[str, str]] = []
    for raw_ln in norm_text.splitlines():
        s = raw_ln.strip()
        if not s:
            continue
        pm = re.match(r"^\[p\.(\d+)\]$", s)
        if pm:
            cur_anchor = f"{source_rel}#p.{pm.group(1)}"
            continue
        lm = re.match(r"^\[(\d{4})\]\s*(.*)$", s)
        if lm:
            cur_anchor = f"{source_rel}:{int(lm.group(1))}"
            s = lm.group(2).strip()
        if not s:
            continue
        # Skip DOI / affiliation / reference header noise lines
        if re.search(r"\bDOI:\s*10\.\d{4,9}/", s, re.I):
            continue
        buffer_lines.append((cur_anchor, s))

    # Merge hyphenated line wraps within same anchor to get clean sentences
    merged_blocks: List[Tuple[str, str]] = []
    for anc, ln in buffer_lines:
        if merged_blocks and merged_blocks[-1][0] == anc and not re.search(r"[.!?。！？；:]$", merged_blocks[-1][1]):
            prev_anc, prev_txt = merged_blocks[-1]
            if prev_txt.endswith("-"):
                merged_blocks[-1] = (prev_anc, prev_txt[:-1] + ln)
            else:
                merged_blocks[-1] = (prev_anc, prev_txt + " " + ln)
        else:
            merged_blocks.append((anc, ln))

    num_re = re.compile(
        r"(?<![A-Za-z0-9_./])([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|倍|-?fold\b|\s+times\b|[x×]\b|万|亿|million|billion|thousand|GB|MB|KB|ng/ml|k\b)?",
        re.I,
    )

    for anc, block in merged_blocks:
        sents = [st.strip() for st in re.split(r"(?<=[.!?。！？；])\s+", block) if len(st.strip()) >= 8]
        for st in sents:
            if len(st) > 600:
                st = st[:600]
            kws = extract_content_keywords(st)
            # 1) Spelled-out multipliers ("three times increased", "twofold")
            for wpat, val_str in WORD_MULTIPLIERS:
                wm = wpat.search(st)
                if wm:
                    occurrences.append({
                        "raw": wm.group(0),
                        "values": [val_str],
                        "kind": "multiplier",
                        "sentence": st,
                        "keywords": kws,
                        "source_anchor": anc,
                    })
            # 2) Numeric literals
            for nm in num_re.finditer(st):
                raw_num = nm.group(1).replace(",", "").lstrip("+")
                unit = (nm.group(2) or "").strip()
                # Skip concatenated cytometry axis labels like 103104105 or 6-digit postal codes
                if "." not in raw_num and len(raw_num.lstrip("-")) >= 6 and not unit:
                    continue
                # Skip years 1970-2039 when bare integer without unit
                if not unit and re.match(r"^(?:19[7-9]\d|20[0-3]\d)$", raw_num):
                    continue
                # Skip Figure / Table / Section / Supplement indices right before the match
                prefix = st[max(0, nm.start() - 18):nm.start()]
                if not unit and re.search(r"(?:Fig\.?|Figure|Table|Tab\.?|Sec\.?|Section|图|表|第)\s*$", prefix, re.I):
                    continue
                window = st[max(0, nm.start() - 12):min(len(st), nm.end() + 18)]
                kind = classify_number_kind(nm.group(0), window)
                vals = sorted(normalize_number_tokens(nm.group(0)))
                if vals:
                    occurrences.append({
                        "raw": nm.group(0).strip(),
                        "values": vals,
                        "kind": kind,
                        "sentence": st,
                        "keywords": kws,
                        "source_anchor": anc,
                    })
        if len(occurrences) >= 1200:
            break
    return occurrences


def parse_output_contract(case_obj: Dict[str, Any]) -> Tuple[List[str], Dict[str, Any]]:
    raw = case_obj.get("output_contract")
    if raw is None:
        return [], {}
    if isinstance(raw, list):
        keys = [str(x) for x in raw if isinstance(x, (str, int))]
        return keys, {k: {"type": "any"} for k in keys}
    if isinstance(raw, dict):
        if "fields" in raw and isinstance(raw["fields"], list):
            keys = []
            meta = {}
            for item in raw["fields"]:
                if isinstance(item, str):
                    keys.append(item)
                    meta[item] = {"type": "any"}
                elif isinstance(item, dict) and "name" in item:
                    k = str(item["name"])
                    keys.append(k)
                    meta[k] = item
            return keys, meta
        keys = [str(k) for k in raw.keys()]
        return keys, raw
    return [], {}


def extract_pdf_pages(pdf_path: Path) -> Tuple[List[str], str, List[str]]:
    warnings: List[str] = []
    try:
        try:
            import pymupdf as fitz_mod  # type: ignore
        except ImportError:
            import fitz as fitz_mod  # type: ignore
        doc = fitz_mod.open(str(pdf_path))
        if doc.is_encrypted:
            return [], "encrypted", ["PDF is encrypted and cannot be read without password."]
        pages = []
        for page in doc:
            blocks = page.get_text("blocks")
            text_blocks = [b for b in blocks if len(b) >= 5 and int(b[6] if len(b) > 6 else 0) == 0 and str(b[4]).strip()]
            width = float(page.rect.width or 600.0)
            mid = width * 0.5
            left = [b for b in text_blocks if float(b[2]) <= mid + 18 and float(b[0]) < mid * 0.85]
            right = [b for b in text_blocks if float(b[0]) >= mid - 18]
            spanning = [b for b in text_blocks if b not in left and b not in right]
            if len(left) >= 3 and len(right) >= 3:
                ordered: List[Any] = []
                top_span = [b for b in spanning if float(b[1]) < min(x[1] for x in left + right) + 40]
                bot_span = [b for b in spanning if b not in top_span]
                ordered.extend(sorted(top_span, key=lambda b: (round(b[1], 1), round(b[0], 1))))
                ordered.extend(sorted(left, key=lambda b: (round(b[1], 1), round(b[0], 1))))
                ordered.extend(sorted(right, key=lambda b: (round(b[1], 1), round(b[0], 1))))
                ordered.extend(sorted(bot_span, key=lambda b: (round(b[1], 1), round(b[0], 1))))
                pages.append("\n\n".join(str(b[4]).strip() for b in ordered))
            else:
                pages.append(page.get_text("text"))
        doc.close()
        if sum(len(p.strip()) for p in pages) >= 120:
            return pages, "pymupdf_column_aware", warnings
        warnings.append("pymupdf extracted <120 chars; checking OCR or fallback extractors.")
    except Exception as e:
        warnings.append(f"pymupdf unavailable or failed: {type(e).__name__}")

    try:
        import pdfplumber  # type: ignore
        pages = []
        with pdfplumber.open(str(pdf_path)) as pdf:
            for p in pdf.pages:
                pages.append(p.extract_text() or "")
        if sum(len(p.strip()) for p in pages) >= 120:
            return pages, "pdfplumber", warnings
    except Exception:
        pass

    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return [], "encrypted", ["PDF is encrypted."]
        pages = [(p.extract_text() or "") for p in reader.pages]
        if sum(len(p.strip()) for p in pages) >= 120:
            return pages, "pypdf", warnings
    except Exception:
        pass

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            if proc.returncode == 0 and len(proc.stdout.strip()) >= 120:
                raw_pages = proc.stdout.split("\f")
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages.pop()
                return raw_pages, "pdftotext_layout", warnings
        except Exception as e:
            warnings.append(f"pdftotext failed: {e}")

    pdftoppm_bin = shutil.which("pdftoppm")
    tesseract_bin = shutil.which("tesseract")
    if pdftoppm_bin and tesseract_bin:
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as tmpd:
                subprocess.run(
                    [pdftoppm_bin, "-png", "-r", "180", "-l", "15", str(pdf_path), os.path.join(tmpd, "page")],
                    check=True,
                    capture_output=True,
                    timeout=90,
                )
                ocr_pages = []
                for img in sorted(Path(tmpd).glob("page*.png")):
                    res = subprocess.run(
                        [tesseract_bin, str(img), "stdout", "-l", "eng+chi_sim"],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=30,
                    )
                    if res.returncode != 0:
                        res = subprocess.run([tesseract_bin, str(img), "stdout"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
                    ocr_pages.append(res.stdout or "")
                if sum(len(p.strip()) for p in ocr_pages) >= 50:
                    warnings.append("Text extracted via OCR fallback (scanned PDF); exact character quotes may contain minor OCR noise.")
                    return ocr_pages, "ocr_tesseract", warnings
        except Exception as e:
            warnings.append(f"OCR fallback failed: {e}")

    warnings.append("No readable text layer (>120 chars) could be extracted from PDF.")
    return [], "no_text_layer", warnings


def extract_docx_text(docx_path: Path) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    try:
        lines: List[str] = []
        with zipfile.ZipFile(str(docx_path), "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", ["Invalid DOCX archive: missing word/document.xml"]
            xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            p_idx = 0
            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "p":
                    texts = [t.text for t in elem.findall(".//w:t", ns) if t.text]
                    joined = "".join(texts).strip()
                    if joined:
                        p_idx += 1
                        lines.append(f"[P{p_idx:03d}] {joined}")
        return "\n".join(lines), warnings
    except Exception as e:
        return "", [f"DOCX parse error: {e}"]


def build_clean_cite_key(surname: str, year: str, title: str, fallback_idx: int) -> str:
    clean_sur = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]", "", surname).lower() or f"ref{fallback_idx}"
    title_words = [
        w.lower()
        for w in re.findall(r"[A-Za-z]{4,}", unicodedata.normalize("NFKC", title))
        if w.lower() not in STOPWORDS_EN
    ]
    tword = title_words[0][:12] if title_words else ""
    yr = re.sub(r"[^0-9a-z]", "", year.lower())[:5]
    key = f"{clean_sur[:14]}{yr}{tword}"
    return key if len(key) >= 4 else f"ref{fallback_idx}_{clean_sur}{yr}"


def parse_bibtex_text(text: str, source_rel: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    pattern = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.MULTILINE)
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            break
        entry_type = m.group(1).lower()
        cite_key = m.group(2).strip()
        line_no = text.count("\n", 0, m.start()) + 1
        brace_depth = 1
        i = m.end()
        while i < len(text) and brace_depth > 0:
            if text[i] == "{":
                brace_depth += 1
            elif text[i] == "}":
                brace_depth -= 1
            i += 1
        body = text[m.end(): max(m.end(), i - 1)]
        pos = i
        if entry_type in ("comment", "preamble", "string"):
            continue
        fields: Dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"(?:\\.|[^\"])*\"|\d+)", body, re.DOTALL):
            fk = fm.group(1).lower()
            fv = fm.group(2).strip()
            if (fv.startswith("{") and fv.endswith("}")) or (fv.startswith('"') and fv.endswith('"')):
                fv = fv[1:-1]
            fv = re.sub(r"\s+", " ", fv.replace("{", "").replace("}", "")).strip()
            fields[fk] = fv
        authors_raw = fields.get("author", "")
        author_list = [a.strip() for a in re.split(r"\s+and\s+", authors_raw) if a.strip()] if authors_raw else []
        first_surname = ""
        if author_list:
            a0 = author_list[0]
            first_surname = a0.split(",")[0].strip() if "," in a0 else a0.split()[-1].strip()
        venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or fields.get("archiveprefix") or ""
        abstract_note = fields.get("abstract") or fields.get("note") or fields.get("annote") or ""
        entries.append({
            "cite_key": cite_key,
            "entry_type": entry_type,
            "authors": author_list,
            "authors_display": ", ".join(author_list) if author_list else "Unknown",
            "first_author_surname": first_surname or cite_key,
            "year": fields.get("year", ""),
            "title": fields.get("title", ""),
            "venue": venue,
            "volume": fields.get("volume", ""),
            "pages": fields.get("pages", ""),
            "doi": fields.get("doi", ""),
            "url": fields.get("url", ""),
            "summary_or_abstract": abstract_note[:1200],
            "evidence_tier": "abstract_or_notes_provided" if len(abstract_note) >= 30 else "metadata_only",
            "source_file": source_rel,
            "source_anchor": f"{source_rel}:{line_no}",
        })
    return entries


def parse_ris_text(text: str, source_rel: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {}
    authors: List[str] = []
    start_line = 1
    for idx, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"entry_type": val}
            authors = []
            start_line = idx
        elif tag in ("AU", "A1"):
            authors.append(val)
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("PY", "Y1"):
            ym = re.search(r"(19|20)\d{2}", val)
            cur["year"] = ym.group(0) if ym else val
        elif tag in ("JO", "T2", "JF"):
            cur["venue"] = val
        elif tag == "VL":
            cur["volume"] = val
        elif tag == "SP":
            cur["sp"] = val
        elif tag == "EP":
            cur["ep"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag in ("AB", "N2"):
            cur["abstract"] = val
        elif tag == "ID":
            cur["id"] = val
        elif tag == "ER":
            if cur.get("title") or authors:
                surname = authors[0].split(",")[0].strip() if authors else "ref"
                yr = cur.get("year", "")
                ck = cur.get("id") or build_clean_cite_key(surname, yr, cur.get("title", ""), len(entries) + 1)
                ab = cur.get("abstract", "")
                pages = f"{cur.get('sp','')}-{cur.get('ep','')}".strip("-")
                entries.append({
                    "cite_key": ck,
                    "entry_type": "article",
                    "authors": authors[:],
                    "authors_display": ", ".join(authors) if authors else "Unknown",
                    "first_author_surname": surname,
                    "year": yr,
                    "title": cur.get("title", ""),
                    "venue": cur.get("venue", ""),
                    "volume": cur.get("volume", ""),
                    "pages": pages,
                    "doi": cur.get("doi", ""),
                    "url": "",
                    "summary_or_abstract": ab[:1200],
                    "evidence_tier": "abstract_or_notes_provided" if len(ab) >= 30 else "metadata_only",
                    "source_file": source_rel,
                    "source_anchor": f"{source_rel}:{start_line}",
                })
            cur = {}
            authors = []
    return entries


def parse_structured_refs_json(data: Any, source_rel: str) -> List[Dict[str, Any]]:
    items: List[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for k in ("references", "citations", "literature", "papers", "bib", "items"):
            if isinstance(data.get(k), list):
                items = data[k]
                break
    out: List[Dict[str, Any]] = []
    for idx, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or it.get("paper_title") or it.get("name") or "").strip()
        authors_raw = it.get("authors") or it.get("author") or []
        if isinstance(authors_raw, str):
            author_list = [x.strip() for x in re.split(r";|\band\b", authors_raw) if x.strip()]
        elif isinstance(authors_raw, list):
            author_list = [str(x).strip() for x in authors_raw if str(x).strip()]
        else:
            author_list = []
        if not title and not author_list:
            continue
        yr = str(it.get("year") or it.get("pub_year") or "").strip()
        surname = ""
        if author_list:
            a0 = author_list[0]
            surname = a0.split(",")[0].strip() if "," in a0 else a0.split()[-1].strip()
        ck = str(it.get("cite_key") or it.get("id") or it.get("key") or build_clean_cite_key(surname, yr, title, idx))
        ab = str(it.get("abstract") or it.get("summary") or it.get("notes") or it.get("findings") or it.get("key_findings") or "").strip()
        out.append({
            "cite_key": ck,
            "entry_type": str(it.get("type") or "article"),
            "authors": author_list,
            "authors_display": ", ".join(author_list) if author_list else "Unknown",
            "first_author_surname": surname or ck,
            "year": yr,
            "title": title,
            "venue": str(it.get("venue") or it.get("journal") or it.get("booktitle") or ""),
            "volume": str(it.get("volume") or ""),
            "pages": str(it.get("pages") or ""),
            "doi": str(it.get("doi") or ""),
            "url": str(it.get("url") or ""),
            "summary_or_abstract": ab[:1500],
            "evidence_tier": "abstract_or_notes_provided" if len(ab) >= 25 else "metadata_only",
            "source_file": source_rel,
            "source_anchor": f"{source_rel}#item_{idx}",
        })
    return out


SURNAME_PART = r"(?:(?:van|de|del|von|der|le|la|De|Van|Von|Le|La|Bosch|Satoh)\s+)?[A-Z][A-Za-z'\-]+"
AUTHOR_ONE_PAT = rf"{SURNAME_PART},\s*(?:[A-Z]\.(?:\s*-\s*[A-Z]\.)?\s*)+"


def split_authors_string(auth_part: str) -> Tuple[List[str], str]:
    """Parse raw author block like 'Artis, D. & Spits, H.' or 'De Obaldia, M. E. & Bhandoola, A.' into structured list."""
    s = auth_part.strip().rstrip(",;")
    has_etal = bool(re.search(r"\bet\s+al\.?", s, re.I) or "等" in s)
    s_clean = re.sub(r",?\s*\bet\s+al\.?", "", s, flags=re.I).strip()
    pairs = re.findall(rf"({AUTHOR_ONE_PAT})", s_clean)
    if pairs:
        authors = [re.sub(r"\s+", " ", p.strip().rstrip(",")) for p in pairs]
    else:
        parts = [p.strip() for p in re.split(r"\s*(?:&|\band\b|;|，|、)\s*", s_clean) if p.strip()]
        authors = parts if parts else ([s_clean] if s_clean else [])
    if has_etal and authors:
        authors.append("others")
    first_sur = ""
    if authors:
        a0 = authors[0]
        first_sur = a0.split(",")[0].strip() if "," in a0 else a0.split()[-1].strip()
    return authors, first_sur


def parse_plain_reference_entry(num: int, raw_orig: str, source_rel: str) -> Dict[str, Any]:
    """Decompose Nature/APA/IEEE/GB-T plain reference string into structured fields."""
    raw = unicodedata.normalize("NFKC", raw_orig).strip()
    raw = re.sub(r"-\s+", "", raw)  # heal line-break hyphens inside words
    raw = re.sub(r"\s+", " ", raw)

    doi_m = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", raw)
    doi = doi_m.group(1).rstrip(".") if doi_m else ""

    # Extract year: prefer (2015) or trailing year
    ym_paren = list(re.finditer(r"\((19[7-9]\d|20[0-3]\d)[a-z]?\)", raw))
    ym_any = list(re.finditer(r"\b(19[7-9]\d|20[0-3]\d)[a-z]?\b", raw))
    year = ""
    year_span = None
    if ym_paren:
        year = ym_paren[-1].group(1)
        year_span = ym_paren[-1].span()
    elif ym_any:
        year = ym_any[-1].group(1)
        year_span = ym_any[-1].span()

    authors_list: List[str] = []
    first_surname = ""
    title = ""
    venue = ""
    volume = ""
    pages = ""

    # Style A: Quoted title (IEEE): A. Author and B. Author, "Title of paper," Venue, vol. X, pp. Y, 2020.
    m_ieee = re.match(r'^(.+?),\s*["“](.+?)["”],?\s*(.+)$', raw)
    # Style B: APA Author (Year). Title. Venue...
    m_apa = re.match(r"^(.+?)\s*\((19[7-9]\d|20[0-3]\d)[a-z]?\)\.\s*(.+?)\.\s*(.+)$", raw)

    if m_ieee:
        auth_raw, title, rest = m_ieee.group(1), m_ieee.group(2).strip().rstrip(".,"), m_ieee.group(3)
        authors_list, first_surname = split_authors_string(auth_raw)
        vm = re.search(r"\bvol\.\s*(\w+)", rest, re.I)
        pm = re.search(r"\bpp?\.\s*([\d\-–]+)", rest, re.I)
        volume = vm.group(1) if vm else ""
        pages = (pm.group(1).replace("–", "--") if pm else "")
        venue = re.split(r",\s*(?:vol\.|no\.|pp\.|\d{4})", rest, flags=re.I)[0].strip(" .,")
    elif m_apa:
        auth_raw, year, title, rest = m_apa.group(1), m_apa.group(2), m_apa.group(3).strip(), m_apa.group(4)
        authors_list, first_surname = split_authors_string(auth_raw)
        jm = re.match(r"^([^,\d]+?)(?:,\s*(\d+)(?:\([^)]+\))?(?:,\s*([\d\-–e]+))?)?\.?$", rest.strip())
        if jm:
            venue = jm.group(1).strip(" .,")
            volume = jm.group(2) or ""
            pages = (jm.group(3) or "").replace("–", "--")
        else:
            venue = rest.strip(" .,")
    else:
        # Style C: Nature / Science / Cell / GB-T:
        # "Artis, D. & Spits, H. The biology of innate lymphoid cells. Nature 517, 293–301 (2015)."
        # Or "Takatori, H. et al. Lymphoid tissue ... immunity. J. Exp. Med. 206, 35–41 (2009)."
        body = raw[:year_span[0]].strip(" .,;") if (year_span and year_span[0] > len(raw) * 0.55) else raw

        # Find end of author block: after 'et al.' OR after the last initial 'X.' before a 4+ letter capitalized title word
        et_m = re.search(r"\bet\s+al\.\s+", body)
        auth_end = None
        if et_m and et_m.end() < len(body) * 0.65:
            auth_end = et_m.end()
        else:
            am_seq = re.match(
                rf"^({AUTHOR_ONE_PAT}(?:(?:\s*,\s*|\s*&\s*|\s+and\s+){AUTHOR_ONE_PAT})*)\s*",
                body,
            )
            if am_seq:
                auth_end = am_seq.end()

        if auth_end:
            auth_part = body[:auth_end].strip()
            rem = body[auth_end:].strip()
        else:
            # Fallback: split at first '. '
            sp = body.split(". ", 1)
            auth_part = sp[0]
            rem = sp[1] if len(sp) > 1 else body

        authors_list, first_surname = split_authors_string(auth_part)

        # Now `rem` is e.g. "The biology of innate lymphoid cells. Nature 517, 293–301"
        # Or "Structural biology. Structural basis for Notch1 engagement... Science 347, 847–853"
        # Match trailing "<Journal Name> <Volume>, <Pages>"
        tail_jvp = re.search(
            r"\.\s+([A-Z][A-Za-z0-9.\s&\-]{1,55}?)\s+(\d+[A-Za-z]?)\s*,\s*([A-Za-z]?\d+(?:\s*[-–]\s*[A-Za-z]?\d+)?)\s*$",
            rem,
        )
        if tail_jvp:
            title = rem[:tail_jvp.start()].strip(" .")
            venue = tail_jvp.group(1).strip()
            volume = tail_jvp.group(2).strip()
            pages = tail_jvp.group(3).replace("–", "--").strip()
        else:
            # Split at last '. ' before journal
            last_dot = rem.rfind(". ")
            if last_dot > 15:
                title = rem[:last_dot].strip(" .")
                venue = rem[last_dot + 2:].strip(" .,;")
            else:
                title = rem.strip(" .")

    if not first_surname:
        am = re.match(r"^((?:(?:van|de|del|von|der|le|la)\s+)?[A-Z][A-Za-z'\-]+|[\u4e00-\u9fff]{2,4})", raw)
        first_surname = am.group(1).replace(" ", "") if am else f"Ref{num}"
    if not authors_list:
        authors_list = [first_surname]
    if not title:
        title = raw[:180]

    disp_authors = [a for a in authors_list if a != "others"]
    authors_display = ", ".join(disp_authors) + (" et al." if "others" in authors_list else "")
    ck = build_clean_cite_key(first_surname, year, title, num)

    return {
        "cite_key": ck,
        "numeric_index": num,
        "entry_type": "article",
        "authors": authors_list,
        "authors_display": authors_display or first_surname,
        "first_author_surname": first_surname,
        "year": year,
        "title": title,
        "venue": venue,
        "volume": volume,
        "pages": pages,
        "doi": doi,
        "url": "",
        "summary_or_abstract": "",
        "raw_reference": raw[:500],
        "evidence_tier": "metadata_only",
        "source_file": source_rel,
        "source_anchor": f"{source_rel}#ref_{num}",
    }


def parse_reference_section_from_text(text: str, source_rel: str) -> List[Dict[str, Any]]:
    m = re.search(
        r"(?:^|\n)\s*(?:#+\s*|\d+\.?\s*)?(?:References|REFERENCES|Bibliography|参考文献)\s*(?:\n|$)",
        text,
    )
    if not m:
        return []
    tail = text[m.end():]
    stop_m = re.search(
        r"\n\s*(?:#+\s*)?(?:Acknowledgements?|Author\s+[Cc]ontributions|Competing\s+(?:financial\s+)?interests|Additional\s+information|Appendix|附录|致谢)\s*\n",
        tail,
    )
    if stop_m and stop_m.start() > 200:
        tail = tail[:stop_m.start()]

    raw_items: List[Tuple[int, str]] = []
    cur_num = 0
    cur_buf: List[str] = []
    for line in tail.splitlines():
        s = re.sub(r"^\[\d{4}\]\s*", "", line.strip())
        if not s or re.match(r"^\[p\.\d+\]$", s):
            continue
        # Skip running headers inside PDF pages
        if re.match(r"^(?:ARTICLE|NATURE\s+COMMUNICATIONS.*|\d{1,2})$", s):
            continue
        nm = re.match(r"^(?:\[(\d{1,3})\]|(\d{1,3})\.)\s+(.+)$", s)
        if nm:
            if cur_num and cur_buf:
                raw_items.append((cur_num, " ".join(cur_buf)))
            cur_num = int(nm.group(1) or nm.group(2))
            cur_buf = [nm.group(3)]
        elif cur_num:
            cur_buf.append(s)
    if cur_num and cur_buf:
        raw_items.append((cur_num, " ".join(cur_buf)))

    return [parse_plain_reference_entry(num, raw, source_rel) for num, raw in raw_items[:120]]


def classify_file_role(rel_path: str, text_sample: str, case_obj: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    low_path = rel_path.lower().replace("\\", "/")
    fname = Path(low_path).name
    if fname == "case.json":
        return "case_spec", None
    if fname in ("task.md", "instruction.md", "prompt.md"):
        return "task_brief", None

    ext = Path(fname).suffix.lower()
    is_bib_content = bool(re.search(r"@(?:article|inproceedings|book|misc|phdthesis|techreport)\s*\{", text_sample[:4000], re.I))
    is_ris_content = bool(re.search(r"^TY\s*-\s*", text_sample[:2000], re.M))

    declared_role = None
    for k, v in case_obj.items():
        if isinstance(v, str) and (v.replace("\\", "/") == rel_path.replace("\\", "/") or Path(v).name == fname):
            declared_role = k.lower()
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str) and (item.replace("\\", "/") == rel_path.replace("\\", "/") or Path(item).name == fname):
                    declared_role = k.lower()

    mismatch: Optional[str] = None
    if ext in (".bib",) or is_bib_content or is_ris_content or ext == ".ris":
        if declared_role and any(w in declared_role for w in ("draft", "paper", "experiment", "method")):
            mismatch = f"File '{rel_path}' is labeled under '{declared_role}' in case.json, but actual content is bibliography data."
        return "bibliography", mismatch

    if any(seg in low_path for seg in ("refs/", "references/", "literature/", "bib/", "citations")):
        return "bibliography", None

    if any(w in fname for w in ("bib", "ref", "citation", "literature")):
        if not any(w in fname for w in ("draft", "intro", "manuscript")):
            return "bibliography", None

    if any(w in fname for w in ("draft", "intro", "related_work", "rewrite", "initial", "bad_", "flawed")):
        return "existing_draft", None

    return "target_paper_material", mismatch


def audit_existing_draft(text: str, rel_path: str) -> Dict[str, Any]:
    cliches: List[str] = []
    for pat in CLICHE_PATTERNS_ZH + CLICHE_PATTERNS_EN:
        for m in re.finditer(pat, text, re.IGNORECASE):
            cliches.append(m.group(0))
    laundry, laundry_reasons = detect_laundry_list(text)
    cite_brackets = re.findall(r"\[(\d+(?:\s*[-,–]\s*\d+)*)\]", text)
    cite_latex = re.findall(r"\\cite\w*\{([^}]+)\}", text)
    cite_ay = re.findall(r"\(([A-Z][A-Za-z'\-]+(?:\s+et\s+al\.)?,?\s*(?:19|20)\d{2}[a-z]?)\)", text)
    return {
        "file": rel_path,
        "char_count": len(text),
        "detected_cliches": cliches[:10],
        "has_laundry_list_risk": laundry,
        "laundry_list_reasons": laundry_reasons,
        "numeric_citations_found": len(cite_brackets),
        "latex_citations_found": len(cite_latex),
        "author_year_citations_found": len(cite_ay),
    }


def extract_anchors_from_target(text: str, rel_path: str) -> Dict[str, List[str]]:
    figs = sorted(set(re.sub(r"\s+", " ", m.group(0)).strip() for m in re.finditer(r"(?:Figure|Fig\.|图)[ \t]*\d+[A-Za-z]?(?:[:：.][^\n]{0,90})?", text)))
    tabs = sorted(set(re.sub(r"\s+", " ", m.group(0)).strip() for m in re.finditer(r"(?:Table|Tab\.|表)[ \t]*\d+[A-Za-z]?(?:[:：.][^\n]{0,90})?", text)))
    secs = []
    std_sec_re = re.compile(
        r"^(?:Abstract|Introduction|Background|Related\s+Work|Results?|Discussion|Conclusions?|Methods?|Materials?\s+and\s+Methods?|Experimental\s+Setup|摘要|引言|相关工作|研究方法|实验结果|讨论|结论)$",
        re.I,
    )
    for line in text.splitlines():
        s = re.sub(r"^\[\d{4}\]\s*", "", line.strip())
        if re.match(r"^(?:#{1,4}\s+.+|\d+(?:\.\d+){0,2}\s+[A-Z\u4e00-\u9fff][^\n]{1,80}|\\(?:sub)*section\*?\{[^}]+\})$", s) or std_sec_re.match(s):
            secs.append(s[:100])
    return {
        "figures": figs[:30],
        "tables": tabs[:30],
        "headings": secs[:40],
    }


def run_start(case_path: Optional[Path], task_path: Optional[Path], root_dir: Path, work_dir: Path, out_dir: Path) -> int:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    texts_dir = work_dir / "extracted_texts"
    texts_dir.mkdir(parents=True, exist_ok=True)

    if (case_path is None or not case_path.exists()) and (root_dir / "case.json").exists():
        case_path = root_dir / "case.json"
    if task_path is None or not task_path.exists():
        for cand in ("task.md", "instruction.md", "prompt.md"):
            if (root_dir / cand).exists():
                task_path = root_dir / cand
                break

    case_obj: Dict[str, Any] = {}
    if case_path and case_path.exists():
        try:
            case_obj = json.loads(case_path.read_text(encoding="utf-8-sig", errors="replace"))
        except Exception as e:
            case_obj = {"_parse_error": str(e)}

    task_md_text = ""
    if task_path and task_path.exists():
        task_md_text = task_path.read_text(encoding="utf-8-sig", errors="replace")
    elif isinstance(case_obj.get("task"), str):
        task_md_text = case_obj["task"]

    case_id = str(case_obj.get("case_id") or case_obj.get("id") or root_dir.name or "case_unknown")
    contract_keys, contract_meta = parse_output_contract(case_obj)

    sources_list: List[Dict[str, Any]] = []
    citation_pool: List[Dict[str, Any]] = []
    seen_cite_keys: Set[str] = set()
    number_occurrences: List[Dict[str, Any]] = []
    target_anchors: Dict[str, Any] = {"figures": [], "tables": [], "headings": []}
    draft_audits: List[Dict[str, Any]] = []
    initial_uncertainties: List[Dict[str, Any]] = []

    def add_citations(items: List[Dict[str, Any]]) -> None:
        for it in items:
            ck = str(it.get("cite_key") or "").strip()
            if not ck:
                continue
            base_ck = ck
            suffix_idx = 0
            while ck in seen_cite_keys:
                existing = next((x for x in citation_pool if x["cite_key"] == ck), None)
                if existing and existing.get("title") and existing.get("title") == it.get("title"):
                    return
                suffix_idx += 1
                ck = f"{base_ck}_{chr(96 + suffix_idx) if suffix_idx <= 26 else suffix_idx}"
            it["cite_key"] = ck
            seen_cite_keys.add(ck)
            citation_pool.append(it)

    all_files: List[Path] = []
    if root_dir.exists():
        for p in sorted(root_dir.rglob("*")):
            if p.is_file() and not p.name.startswith("."):
                try:
                    p.resolve().relative_to(work_dir.resolve())
                    continue
                except ValueError:
                    pass
                try:
                    p.resolve().relative_to(out_dir.resolve())
                    continue
                except ValueError:
                    pass
                all_files.append(p)

    for fpath in all_files:
        rel = str(fpath.relative_to(root_dir)).replace("\\", "/")
        raw_bytes = fpath.read_bytes()
        f_sha = sha256_bytes(raw_bytes)
        ext = fpath.suffix.lower()
        extracted_text = ""
        backend = "utf8_text"
        file_warnings: List[str] = []

        if ext == ".pdf":
            pages, backend, file_warnings = extract_pdf_pages(fpath)
            chunks = []
            for idx, pg in enumerate(pages, 1):
                chunks.append(f"[p.{idx}]\n{pg.strip()}")
            extracted_text = "\n\n".join(chunks)
        elif ext == ".docx":
            extracted_text, file_warnings = extract_docx_text(fpath)
            backend = "stdlib_docx_xml"
        elif ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip", ".tar", ".gz"):
            backend = "binary_skipped"
        else:
            raw_txt = raw_bytes.decode("utf-8-sig", errors="replace")
            if ext not in (".json", ".bib", ".ris"):
                numbered = [f"[{i:04d}] {ln}" for i, ln in enumerate(raw_txt.splitlines(), 1)]
                extracted_text = "\n".join(numbered)
            else:
                extracted_text = raw_txt

        role, mismatch_note = classify_file_role(rel, extracted_text[:5000], case_obj)
        if mismatch_note:
            initial_uncertainties.append({
                "type": "label_content_mismatch",
                "source": rel,
                "detail": mismatch_note,
                "handling": "Classified by actual file content rather than nominal label.",
            })
        for w in file_warnings:
            initial_uncertainties.append({
                "type": "extraction_warning",
                "source": rel,
                "detail": w,
                "handling": f"Backend={backend}",
            })

        out_txt_rel = None
        if extracted_text.strip() and role not in ("case_spec",):
            slug_file = f"{safe_slug(rel)}.txt"
            (texts_dir / slug_file).write_text(extracted_text, encoding="utf-8")
            out_txt_rel = f"extracted_texts/{slug_file}"

        sources_list.append({
            "rel": rel,
            "bytes": len(raw_bytes),
            "sha256": f_sha,
            "role": role,
            "extractor": backend,
            "extracted_chars": len(extracted_text),
            "extracted_text_file": out_txt_rel,
            "warnings": file_warnings,
        })

        # Populate contextual number occurrences ONLY from authoritative materials (not flawed_draft!)
        if extracted_text and role in ("target_paper_material", "bibliography"):
            number_occurrences.extend(extract_contextual_numbers(extracted_text, rel))

        raw_utf8 = raw_bytes.decode("utf-8-sig", errors="replace") if ext not in (".pdf", ".docx") else extracted_text
        if ext == ".bib" or (role == "bibliography" and "@" in raw_utf8):
            add_citations(parse_bibtex_text(raw_utf8, rel))
        if ext == ".ris":
            add_citations(parse_ris_text(raw_utf8, rel))
        if ext == ".json" and role != "case_spec":
            try:
                jobj = json.loads(raw_utf8)
                add_citations(parse_structured_refs_json(jobj, rel))
            except Exception:
                pass
        if ext in (".csv", ".tsv") and role == "bibliography":
            delim = "\t" if ext == ".tsv" else ","
            reader = csv.DictReader(io.StringIO(raw_utf8), delimiter=delim)
            rows = list(reader)
            add_citations(parse_structured_refs_json(rows, rel))
        if ext == ".pdf" and role == "bibliography":
            first_pg = extracted_text[:2500]
            ym = re.search(r"\b(19[7-9]\d|20[0-3]\d)\b", first_pg)
            yr = ym.group(1) if ym else ""
            lines_nonempty = [ln.strip() for ln in first_pg.splitlines() if ln.strip() and not ln.strip().startswith("[p.")]
            title_guess = lines_nonempty[0][:180] if lines_nonempty else fpath.stem
            ck = build_clean_cite_key(fpath.stem[:12], yr, title_guess, len(citation_pool) + 1)
            add_citations([{
                "cite_key": ck,
                "entry_type": "article",
                "authors": [],
                "authors_display": lines_nonempty[1][:120] if len(lines_nonempty) > 1 else "See fulltext",
                "first_author_surname": ck,
                "year": yr,
                "title": title_guess,
                "venue": "",
                "volume": "",
                "pages": "",
                "doi": "",
                "url": "",
                "summary_or_abstract": first_pg[:1500],
                "evidence_tier": "fulltext_provided",
                "source_file": rel,
                "source_anchor": f"{rel}#p.1",
            }])

        if role in ("target_paper_material", "existing_draft") and extracted_text:
            ref_sec_items = parse_reference_section_from_text(extracted_text, rel)
            add_citations(ref_sec_items)
            anc = extract_anchors_from_target(extracted_text, rel)
            for k in ("figures", "tables", "headings"):
                for item in anc[k]:
                    if item not in target_anchors[k]:
                        target_anchors[k].append(item)

        if role == "existing_draft" and extracted_text:
            draft_audits.append(audit_existing_draft(extracted_text, rel))

    add_citations(parse_structured_refs_json(case_obj, "case.json"))

    content_sources = [s for s in sources_list if s["role"] not in ("case_spec", "task_brief") and s["extracted_chars"] > 0]
    has_readable_material = len(content_sources) > 0 or bool(task_md_text.strip() and len(citation_pool) > 0)

    if len(citation_pool) == 0:
        initial_uncertainties.append({
            "type": "empty_citation_pool",
            "source": "/input",
            "detail": "No structured bibliography or reference entries were found in input materials.",
            "handling": "Do NOT fabricate external citations or DOIs; use [CITATION_NEEDED: topic] placeholders and log in human_confirm.",
        })

    combined_spec = json.dumps(case_obj, ensure_ascii=False) + "\n" + task_md_text
    lang_hint = str(case_obj.get("language") or "")
    if not lang_hint:
        if re.search(r"双语|bilingual", combined_spec, re.I):
            lang_hint = "bilingual"
        elif re.search(r"\bin\s+English\b|英文撰写|英文引言|English\s+manuscript", combined_spec, re.I):
            lang_hint = "en"
        elif re.search(r"中文撰写|中文引言|简体中文", combined_spec):
            lang_hint = "zh"
        else:
            sample_body = ""
            for s in content_sources:
                if s["extracted_text_file"]:
                    sample_body += (work_dir / s["extracted_text_file"]).read_text(encoding="utf-8")[:2000]
            cjk_count = len(re.findall(r"[\u4e00-\u9fff]", sample_body))
            lang_hint = "zh" if cjk_count > 120 else ("en" if len(sample_body) > 200 else "zh")

    cite_style_hint = str(case_obj.get("citation_style") or case_obj.get("reference_style") or "")
    if not cite_style_hint:
        if re.search(r"\\cite|latex|bibtex", combined_spec, re.I):
            cite_style_hint = "latex"
        elif re.search(r"APA|author[- ]year|著者[-—]?出版年", combined_spec, re.I):
            cite_style_hint = "author_year"
        elif re.search(r"GB/?T\s*7714", combined_spec, re.I):
            cite_style_hint = "gb7714_numeric"
        else:
            cite_style_hint = "ieee_numeric"
            initial_uncertainties.append({
                "type": "unspecified_venue_format",
                "source": "task_spec",
                "detail": "Target journal/conference citation style not explicitly pinned.",
                "handling": "Defaulted to standard numbered bracket citations [1] (IEEE/GB-T compatible) while preserving cite_key mapping for instant style switching.",
            })

    sources_payload = {
        "case_id": case_id,
        "generated_at": utc_now_iso(),
        "root_dir": str(root_dir),
        "has_readable_material": has_readable_material,
        "detected_language": lang_hint,
        "detected_citation_style": cite_style_hint,
        "output_contract_keys": contract_keys,
        "output_contract_meta": contract_meta,
        "files": sources_list,
    }
    (work_dir / "sources.json").write_text(json.dumps(sources_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "citation_pool.json").write_text(json.dumps(citation_pool, ensure_ascii=False, indent=2), encoding="utf-8")

    fact_payload = {
        "case_id": case_id,
        "target_anchors": target_anchors,
        "draft_audits": draft_audits,
        "number_occurrences_count": len(number_occurrences),
        "number_occurrences": number_occurrences,
        "initial_uncertainties": initial_uncertainties,
    }
    (work_dir / "fact_pool.json").write_text(json.dumps(fact_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    plan_path = work_dir / "writing_plan.json"
    if not plan_path.exists():
        skeleton = {
            "case_id": case_id,
            "task_mode": "draft_new_or_revise",
            "title": "Introduction and Related Work",
            "language": lang_hint,
            "citation_style": cite_style_hint,
            "audience_and_genre": "Peer-reviewed academic research article",
            "research_background": {
                "domain_context": "",
                "concrete_problem_and_constraints": "",
                "why_now_significance": "",
                "prose": "",
            },
            "related_work": {
                "comparison_dimensions": [
                    "Problem Setting & Scope",
                    "Core Methodology / Route",
                    "Key Conditions & Data",
                    "Known Limitations",
                ],
                "groups": [
                    {
                        "group_id": "G1",
                        "route_name": "",
                        "grouping_rationale": "",
                        "cited_works": [
                            {
                                "cite_key": "",
                                "core_finding": "",
                                "applicable_conditions": "",
                                "limitation": "",
                                "source_anchor": "",
                                "source_quote": "",
                            }
                        ],
                        "comparative_synthesis": "",
                    }
                ],
                "prose": "",
            },
            "research_gap": {
                "gaps": [
                    {
                        "gap_id": "GAP1",
                        "derived_from_groups": ["G1"],
                        "derived_from_cite_keys": [],
                        "unresolved_bottleneck": "",
                        "how_this_work_fills_gap": "",
                        "basis_type": "evidence_backed",
                    }
                ],
                "prose": "",
            },
            "contributions": {
                "items": [
                    {
                        "contrib_id": "C1",
                        "statement": "",
                        "internal_evidence_anchor": "",
                        "evidence_quote": "",
                        "scope_boundary": "",
                    }
                ],
                "roadmap_closing": "",
                "prose": "",
            },
            "bilingual_translation": {
                "enabled": lang_hint == "bilingual",
                "secondary_language": "en" if lang_hint == "zh" else "zh",
                "introduction_prose": "",
                "related_work_prose": "",
            },
            "claims_and_citations": [
                {
                    "claim_id": "CL1",
                    "section": "contributions",
                    "claim_text": "",
                    "cite_keys": [],
                    "numbers_used": [],
                    "source_anchor": "",
                    "source_quote": "",
                    "status_hint": "verified",
                }
            ],
            "change_records": [],
            "uncertainty": initial_uncertainties,
            "human_confirm": [],
            "contract_answers": {k: None for k in contract_keys},
        }
        plan_path.write_text(json.dumps(skeleton, ensure_ascii=False, indent=2), encoding="utf-8")

    brief_lines = [
        f"# Writing Brief — `{case_id}`",
        "",
        "## 1. Execution Parameters & Constraints",
        f"- **Detected Language**: `{lang_hint}` | **Citation Style**: `{cite_style_hint}`",
        f"- **Readable Content Files**: {len(content_sources)} | **Citation Pool Entries**: {len(citation_pool)} | **Contextual Number Sentences**: {len(number_occurrences)}",
        f"- **Required `output_contract` Keys**: `{contract_keys if contract_keys else '(standard schema)'}`",
        "",
        "## 2. Task Specification Summary",
        task_md_text[:3000] if task_md_text else "(No separate task.md found; inspect case.json)",
        "",
        "## 3. Input Files Inventory (`work/extracted_texts/`)",
    ]
    for s in sources_list:
        brief_lines.append(
            f"- `{s['rel']}` — role=`{s['role']}`, extractor=`{s['extractor']}`, chars={s['extracted_chars']}, text_file=`{s['extracted_text_file']}`"
        )
    brief_lines.extend(["", "## 4. Available Citation Pool (`work/citation_pool.json` — ONLY cite from here!)"])
    if citation_pool:
        brief_lines.append("| cite_key | Year | Authors | Venue | Evidence Tier | Title (truncated) | Anchor |")
        brief_lines.append("|---|---|---|---|---|---|---|")
        for c in citation_pool[:60]:
            t_short = (c.get("title") or "").replace("|", " ")[:65]
            au_short = (c.get("authors_display") or "").replace("|", " ")[:28]
            v_short = (c.get("venue") or "").replace("|", " ")[:24]
            brief_lines.append(
                f"| `{c['cite_key']}` | {c.get('year','')} | {au_short} | {v_short} | `{c.get('evidence_tier','')}` | {t_short} | `{c.get('source_anchor','')}` |"
            )
    else:
        brief_lines.append("- **EMPTY CITATION POOL**: Do NOT invent any bibliography! Use `[CITATION_NEEDED: ...]` and add items to `human_confirm`.")

    brief_lines.extend([
        "",
        "## 5. Target Paper Internal Anchors (`work/fact_pool.json`)",
        f"- **Headings**: {target_anchors['headings'][:15]}",
        f"- **Figures**: {target_anchors['figures'][:12]}",
        f"- **Tables**: {target_anchors['tables'][:12]}",
    ])
    if draft_audits:
        brief_lines.extend(["", "## 6. Existing Draft Diagnostics (Must Fix & Log in `change_records`!)"])
        for da in draft_audits:
            brief_lines.append(f"- `{da['file']}`: cliches={da['detected_cliches']}, laundry_list_risk={da['has_laundry_list_risk']} {da.get('laundry_list_reasons',[])}")
    if initial_uncertainties:
        brief_lines.extend(["", "## 7. Initial Warnings / Uncertainties Detected"])
        for u in initial_uncertainties:
            brief_lines.append(f"- [{u['type']}] `{u['source']}`: {u['detail']}")

    (work_dir / "brief.md").write_text("\n".join(brief_lines) + "\n", encoding="utf-8")

    early_status = "partial" if has_readable_material else "unable"
    early_reason = (
        "Stage 1 material ingestion and contextual citation/fact indexing finished; awaiting structured drafting and verification."
        if has_readable_material
        else "No readable source paper, draft, or bibliography materials found under input directory; refusing to fabricate content."
    )
    early_result: Dict[str, Any] = {
        "schema_version": "intro-related-work-writer/2.0",
        "case_id": case_id,
        "status": early_status,
        "status_reason": early_reason,
        "sources": sources_list,
        "citation_pool_count": len(citation_pool),
        "uncertainty": initial_uncertainties,
        "human_confirm": [] if has_readable_material else ["Please supply source paper draft/facts and candidate bibliography files under /input."],
        "change_records": [],
    }
    for k in contract_keys:
        if k not in early_result:
            early_result[k] = None
    (out_dir / "result.json").write_text(json.dumps(early_result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "stage": "start",
        "case_id": case_id,
        "status": early_status,
        "sources_count": len(sources_list),
        "citation_pool_count": len(citation_pool),
        "contextual_numbers_count": len(number_occurrences),
        "contract_keys": contract_keys,
        "brief": str(work_dir / "brief.md"),
    }, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Scan and extract materials for Introduction & Related Work writing.")
    ap.add_argument("--case", type=Path, default=Path("/input/case.json"))
    ap.add_argument("--task", type=Path, default=Path("/input/task.md"))
    ap.add_argument("--root", type=Path, default=Path("/input"))
    ap.add_argument("--work", type=Path, default=Path("/app/work"))
    ap.add_argument("--out", type=Path, default=Path("/app/output"))
    args = ap.parse_args()
    return run_start(args.case, args.task, args.root, args.work, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
