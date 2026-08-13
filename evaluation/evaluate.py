"""
evaluate.py
-----------
Evaluation framework for the PII Redaction Tool.

Three evaluation modes:
  1. Text-Match Recall (PRIMARY) — checks whether each original PII string is
     still present in the redacted document.  Immune to the "fake looks like PII"
     problem that inflates the old residual-count metric.
  2. Residual entity scan (SECONDARY) — re-runs the detector on the redacted doc.
     Useful for spotting entirely new PII introduced by bad replacement, but
     over-counts because realistic fake values trigger the detector.
  3. Ground-truth comparison (optional) — if evaluation/ground_truth.json exists,
     computes true Precision / Recall / F1 with span-overlap matching.

Usage
-----
  # From project root:
  python -m evaluation.evaluate
  python -m evaluation.evaluate \\
      --original "Red Herring Prospectus.docx" \\
      --redacted "Red Herring Prospectus_redacted.docx" \\
      --mapping  "mapping_report.txt" \\
      --ground-truth evaluation/ground_truth.json \\
      --sample-size 50 \\
      --output evaluation/evaluation_report.md
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import textwrap
from collections import defaultdict
from datetime import datetime
from typing import Any

# Ensure the project root is on the path when run as a module
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from src.docx_handler import DocxHandler
from src.entity_types import PIIEntity, PIIType
from src.pii_detector import PIIDetector


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _extract_all_text(docx_path: str) -> list[dict]:
    """Return the paragraph dicts from DocxHandler for *docx_path*."""
    handler = DocxHandler()
    return handler.read_docx(docx_path)


def _detect_all(para_dicts: list[dict], detector: PIIDetector) -> list[PIIEntity]:
    """Run the detector over every paragraph dict and return a flat entity list."""
    all_entities: list[PIIEntity] = []
    for pd in para_dicts:
        text = pd.get("full_text", "")
        if not text.strip():
            continue
        # Chunk guard (mirrors main.py behaviour)
        if len(text) <= 100_000:
            all_entities.extend(detector.detect(text))
        else:
            offset = 0
            while offset < len(text):
                chunk = text[offset: offset + 100_000]
                if offset + 100_000 < len(text):
                    ws = chunk.rfind(" ")
                    if ws > 50_000:
                        chunk = chunk[:ws]
                for ent in detector.detect(chunk):
                    all_entities.append(
                        PIIEntity(ent.text, ent.pii_type,
                                  ent.start + offset, ent.end + offset,
                                  ent.confidence)
                    )
                offset += len(chunk)
    return all_entities


def _count_by_type(entities: list[PIIEntity]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for e in entities:
        counts[e.pii_type.name] += 1
    return dict(counts)


def _parse_mapping_report(mapping_path: str) -> dict[str, str]:
    """
    Parse mapping_report.txt produced by PIIReplacer.get_mapping_report().

    Handles both arrow styles:
      'real_value'  -> 'fake_value'   (current ASCII format)
      'real_value'  -> 'fake_value'   (legacy Unicode arrow)
    Also prints the report timestamp if found (for provenance verification).
    Returns {real: fake}.
    """
    mapping: dict[str, str] = {}
    if not os.path.isfile(mapping_path):
        return mapping
    with open(mapping_path, encoding="utf-8") as fh:
        for line in fh:
            raw = line.strip()
            # Print timestamp header for provenance
            if raw.startswith("Generated :"):
                print(f"    >> Mapping report timestamp: {raw[len('Generated :'):].strip()}")
            # Support both arrow styles
            arrow = " -> " if " -> " in raw else (" \u2192 " if " \u2192 " in raw else None)
            if arrow is None:
                continue
            parts = raw.split(arrow, maxsplit=1)
            if len(parts) != 2:
                continue
            real = parts[0].strip().strip("'\"")
            fake = parts[1].strip().strip("'\"")
            mapping[real] = fake
    return mapping


def _check_consistency(mapping: dict[str, str]) -> list[str]:
    """Return a list of inconsistency descriptions (empty == all good)."""
    issues: list[str] = []
    # Reverse mapping: fake → list of reals that map to it
    reverse: dict[str, list[str]] = defaultdict(list)
    for real, fake in mapping.items():
        reverse[fake].append(real)
    for fake, reals in reverse.items():
        if len(reals) > 1:
            issues.append(
                f"Fake value '{fake}' is shared by {len(reals)} real values: "
                + ", ".join(f"'{r}'" for r in reals[:5])
            )
    return issues


# ─────────────────────────────────────────────────────────────────────────────
# Text-match recall (PRIMARY metric)
# ─────────────────────────────────────────────────────────────────────────────

def _full_text(para_dicts: list[dict]) -> str:
    """Concatenate all paragraph texts into one searchable string."""
    return "\n".join(pd.get("full_text", "") for pd in para_dicts)


def _evaluate_text_replacement(
    orig_entities: list[PIIEntity],
    orig_paras: list[dict],
    red_paras: list[dict],
    orig_doc_path: str,
) -> dict[str, Any]:
    """
    Primary recall metric: check whether each *original* PII string still
    appears verbatim in the redacted document.

    Logic
    -----
    - For every unique entity text detected in the original, search the full
      redacted text (case-sensitive).  If the string is gone  → successfully
      redacted.  If still present → leaked.
    - Also run targeted checks for emails, phones, person names, CINs, PANs
      and URLs using the original entity lists directly.

    Returns a dict with keys:
        total_unique      – number of unique PII strings examined
        redacted_count    – count successfully removed
        leaked_count      – count still present
        recall            – redacted_count / total_unique
        by_type           – per-PIIType breakdown dict
        targeted          – list of {check, orig_count, leaked, recall} dicts
        leaked_samples    – up to 20 leaked entity texts (for report)
    """
    orig_full = _full_text(orig_paras)
    red_full  = _full_text(red_paras)

    # ── Per-entity-text search ────────────────────────────────────────────
    # Deduplicate by (text, pii_type) — same text appearing as two types counts once per type
    seen: set[tuple[str, str]] = set()
    by_type: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "redacted": 0, "leaked": 0}
    )
    leaked_samples: list[str] = []
    total_unique = 0
    redacted_count = 0
    leaked_count = 0

    for ent in orig_entities:
        key = (ent.text, ent.pii_type.name)
        if key in seen:
            continue
        seen.add(key)

        total_unique += 1
        by_type[ent.pii_type.name]["total"] += 1

        if ent.text in red_full:
            leaked_count += 1
            by_type[ent.pii_type.name]["leaked"] += 1
            if len(leaked_samples) < 20:
                leaked_samples.append(f"{ent.pii_type.name}: {ent.text!r}")
        else:
            redacted_count += 1
            by_type[ent.pii_type.name]["redacted"] += 1

    recall = redacted_count / total_unique if total_unique > 0 else 0.0

    # ── Targeted checks by high-value type ───────────────────────────────
    targeted: list[dict[str, Any]] = []
    for check_type, label in [
        (PIIType.EMAIL,       "Emails"),
        (PIIType.PHONE,       "Phone numbers"),
        (PIIType.PERSON_NAME, "Person names"),
        (PIIType.CIN,         "CIN numbers"),
        (PIIType.PAN,         "PAN numbers"),
        (PIIType.URL,         "URLs"),
    ]:
        type_entities = [e for e in orig_entities if e.pii_type == check_type]
        unique_texts  = list({e.text for e in type_entities})
        if not unique_texts:
            continue
        leaked_texts = [t for t in unique_texts if t in red_full]
        n_leaked = len(leaked_texts)
        n_orig   = len(unique_texts)
        targeted.append({
            "check":      f"Original {label} in redacted doc",
            "orig_count": n_orig,
            "leaked":     n_leaked,
            "recall":     (n_orig - n_leaked) / n_orig if n_orig > 0 else 1.0,
            "examples":   leaked_texts[:3],
        })

    return {
        "total_unique":   total_unique,
        "redacted_count": redacted_count,
        "leaked_count":   leaked_count,
        "recall":         recall,
        "by_type":        dict(by_type),
        "targeted":       targeted,
        "leaked_samples": leaked_samples,
    }


def _sample_entities(
    entities: list[PIIEntity],
    para_dicts: list[dict],
    n: int,
    seed: int,
) -> list[dict[str, str]]:
    """
    Randomly sample up to *n* entities.  For each, retrieve ±80 chars of context.
    Returns list of dicts: {text, type, context, confidence}.
    """
    # Build a flat text-per-para lookup for context retrieval
    rng = random.Random(seed)
    sampled = rng.sample(entities, min(n, len(entities)))
    # Build a map from entity text to its paragraph for context
    text_to_para: dict[str, str] = {}
    for pd in para_dicts:
        ft = pd.get("full_text", "")
        for ent in sampled:
            if ent.text in ft and ent.text not in text_to_para:
                text_to_para[ent.text] = ft

    rows: list[dict[str, str]] = []
    for ent in sampled:
        para_text = text_to_para.get(ent.text, "")
        if para_text:
            local_idx = para_text.find(ent.text)
            if local_idx != -1:
                ctx_start = max(0, local_idx - 80)
                ctx_end = min(len(para_text), local_idx + len(ent.text) + 80)
                ctx = (
                    ("…" if ctx_start > 0 else "")
                    + para_text[ctx_start:ctx_end].replace("\n", " ")
                    + ("…" if ctx_end < len(para_text) else "")
                )
            else:
                ctx = para_text[:160].replace("\n", " ")
        else:
            ctx = "(context unavailable)"

        rows.append({
            "text": ent.text,
            "type": ent.pii_type.name,
            "confidence": f"{ent.confidence:.2f}",
            "context": ctx,
        })
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Ground-truth comparison (Mode 2)
# ─────────────────────────────────────────────────────────────────────────────

def _span_overlap_ratio(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    """Intersection-over-union for two spans."""
    overlap = max(0, min(a_end, b_end) - max(a_start, b_start))
    union = max(a_end, b_end) - min(a_start, b_start)
    return overlap / union if union > 0 else 0.0


def _compare_ground_truth(
    detected: list[PIIEntity],
    gt_path: str,
    overlap_threshold: float = 0.5,
) -> dict[str, Any]:
    """
    Compare detected entities against a ground-truth JSON file.

    GT format: [{"text": "...", "type": "PERSON_NAME", "start": 0, "end": 12}, ...]

    Returns dict with keys: precision, recall, f1, tp, fp, fn, per_type.
    """
    with open(gt_path, encoding="utf-8") as fh:
        gt_list: list[dict] = json.load(fh)

    # Convert GT to pseudo-PIIEntity objects (namedtuple-style dicts)
    gt_entities = [
        PIIEntity(
            text=g["text"],
            pii_type=PIIType[g["type"]],
            start=g["start"],
            end=g["end"],
        )
        for g in gt_list
        if g.get("type") in PIIType.__members__
    ]

    matched_gt: set[int] = set()
    matched_det: set[int] = set()

    for di, det_ent in enumerate(detected):
        for gi, gt_ent in enumerate(gt_entities):
            if gi in matched_gt:
                continue
            ratio = _span_overlap_ratio(
                det_ent.start, det_ent.end, gt_ent.start, gt_ent.end
            )
            if ratio >= overlap_threshold:
                matched_gt.add(gi)
                matched_det.add(di)
                break

    tp = len(matched_det)
    fp = len(detected) - tp
    fn = len(gt_entities) - len(matched_gt)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )

    # Per-type breakdown
    per_type: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for di in matched_det:
        per_type[detected[di].pii_type.name]["tp"] += 1
    for di, det in enumerate(detected):
        if di not in matched_det:
            per_type[det.pii_type.name]["fp"] += 1
    for gi, gt in enumerate(gt_entities):
        if gi not in matched_gt:
            per_type[gt.pii_type.name]["fn"] += 1

    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "total_detected": len(detected),
        "total_gt": len(gt_entities),
        "per_type": dict(per_type),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Report generation
# ─────────────────────────────────────────────────────────────────────────────

def _pct(num: float) -> str:
    return f"{num * 100:.1f}%"


def _build_report(
    original_path: str,
    redacted_path: str,
    orig_entities: list[PIIEntity],
    red_entities: list[PIIEntity],
    mapping: dict[str, str],
    consistency_issues: list[str],
    sample_rows: list[dict[str, str]],
    gt_results: dict[str, Any] | None,
    tm_results: dict[str, Any] | None = None,
) -> str:
    """Assemble the full markdown evaluation report."""

    orig_counts = _count_by_type(orig_entities)
    red_counts = _count_by_type(red_entities)
    all_types = sorted(set(list(orig_counts.keys()) + list(red_counts.keys())))

    total_orig = len(orig_entities)
    total_red = len(red_entities)
    residual_rate = total_red / total_orig if total_orig > 0 else 0.0
    est_recall = 1.0 - residual_rate

    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines: list[str] = []

    # ── Cover ────────────────────────────────────────────────────────────
    lines += [
        "# PII Redaction Evaluation Report",
        "",
        f"> **Generated:** {now}  ",
        f"> **Original document:** `{os.path.basename(original_path)}`  ",
        f"> **Redacted document:** `{os.path.basename(redacted_path)}`  ",
        "",
        "---",
        "",
    ]

    # ── Executive Summary ────────────────────────────────────────────────
    lines += [
        "## 1. Executive Summary",
        "",
    ]

    # Primary: Text-Match Recall
    if tm_results:
        tm = tm_results
        tm_recall = tm["recall"]
        tm_status = "Excellent" if tm_recall >= 0.95 else ("Good" if tm_recall >= 0.80 else "Needs improvement")
        lines += [
            "### Text-Match Recall (Primary Metric)",
            "",
            "> This metric directly checks whether each original PII string still appears",
            "> verbatim in the redacted document. It is **not** affected by the detector",
            "> firing on realistic fake replacements.",
            "",
            "| Metric | Value |",
            "|--------|-------|",
            f"| Unique PII values in original | **{tm['total_unique']}** |",
            f"| Successfully redacted (not found in output) | **{tm['redacted_count']}** |",
            f"| Leaked PII (still found verbatim in output) | **{tm['leaked_count']}** |",
            f"| **Text-Match Recall** | **{_pct(tm_recall)}** ({tm_status}) |",
            f"| Unique real→fake mappings | **{len(mapping)}** |",
            f"| Consistency issues | **{len(consistency_issues)}** |",
            "",
            "### Per-Type Text-Match Recall",
            "",
            "| PII Type | Unique Values | Redacted | Leaked | Recall |",
            "|----------|:-------------:|:--------:|:------:|:------:|",
        ]
        for t in sorted(tm["by_type"].keys()):
            d = tm["by_type"][t]
            tot  = d["total"]
            red  = d["redacted"]
            lkd  = d["leaked"]
            rec  = red / tot if tot > 0 else 1.0
            flag = "✅" if rec >= 0.95 else ("⚠️" if rec >= 0.80 else "❌")
            lines.append(f"| `{t}` | {tot} | {red} | {lkd} | {_pct(rec)} {flag} |")

        if tm["targeted"]:
            lines += [
                "",
                "### Targeted Checks (High-Value PII Types)",
                "",
                "| Check | Unique in Original | Leaked | Recall | Status |",
                "|-------|:-----------------:|:------:|:------:|:------:|",
            ]
            for tc in tm["targeted"]:
                rec_flag = "✅" if tc["recall"] >= 0.95 else ("⚠️" if tc["recall"] >= 0.80 else "❌")
                lines.append(
                    f"| {tc['check']} | {tc['orig_count']} | {tc['leaked']} "
                    f"| {_pct(tc['recall'])} | {rec_flag} |"
                )
                if tc["examples"]:
                    ex_str = ", ".join(f"`{e}`" for e in tc["examples"])
                    lines.append(f"| *(leaked examples: {ex_str})* | | | | |")

        if tm["leaked_samples"]:
            lines += [
                "",
                "### Leaked PII Samples (up to 20)",
                "",
                "The following original PII strings were found verbatim in the redacted document:",
                "",
            ]
            for sample in tm["leaked_samples"]:
                lines.append(f"- `{sample}`")
        else:
            lines += [
                "",
                "> ✅ **No verbatim PII leakage detected.** "
                "None of the original PII strings appear unchanged in the redacted document.",
            ]
    else:
        # Fallback: old residual metric
        lines += [
            "| Metric | Value |",
            "|--------|-------|",
            f"| PII entities in original | **{total_orig}** |",
            f"| Residual PII in redacted | **{total_red}** |",
            f"| Estimated redaction recall | **{_pct(est_recall)}** |",
            f"| Unique real->fake mappings | **{len(mapping)}** |",
            f"| Consistency issues found | **{len(consistency_issues)}** |",
        ]

    lines += ["", "---", ""]

    # ── Residual Entity Scan (secondary) ─────────────────────────────────
    lines += [
        "## 2. Residual Entity Detection (Secondary Metric)",
        "",
        "> **Note:** This metric re-runs the PII detector on the redacted document.",
        "> Because we replace real PII with realistic-looking fake alternatives",
        "> (e.g., real company names → fake company names), the detector naturally",
        "> fires on these fakes, inflating the \"residual\" count. The Text-Match",
        "> evaluation in Section 1 is the more accurate measure of redaction quality.",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Detector hits in original | {total_orig} |",
        f"| Detector hits in redacted | {total_red} |",
        f"| Raw residual rate | {_pct(residual_rate)} |",
        f"| Naive recall estimate | {_pct(est_recall)} *(inflated by fake-PII hits)* |",
        "",
        "### Per-Type Detector Counts",
        "",
        "| PII Type | Original Hits | Redacted Hits | Raw Rate |",
        "|----------|:-------------:|:-------------:|:--------:|",
    ]
    for t in all_types:
        o = orig_counts.get(t, 0)
        r = red_counts.get(t, 0)
        rate = (1 - r / o) if o > 0 else 1.0
        lines.append(f"| `{t}` | {o} | {r} | {_pct(rate)} |")

    expected_zero = {"SSN", "CREDIT_CARD", "IP_ADDRESS"}
    zero_types = [t for t in PIIType.__members__ if orig_counts.get(t, 0) == 0]
    expected_zero_found = [t for t in zero_types if t in expected_zero]
    unexpected_zero = [t for t in zero_types if t not in expected_zero]

    lines += [
        "",
        f"> **Expected zero-count types** (not typical in Indian financial docs): "
        f"{', '.join(f'`{t}`' for t in sorted(expected_zero_found)) or 'none'}",
        f"> **Unexpected zero-count types** (may indicate detector gaps): "
        f"{', '.join(f'`{t}`' for t in sorted(unexpected_zero)) or 'none'}",
        "",
        "---",
        "",
    ]

    # ── Consistency report ───────────────────────────────────────────────
    lines += [
        "## 3. Consistency Report",
        "",
        f"- **Total unique real PII values mapped:** {len(mapping)}",
        f"- **Consistency issues:** {len(consistency_issues)}",
        "",
    ]
    if consistency_issues:
        lines.append("> [!WARNING]")
        lines.append("> The following inconsistencies were detected:")
        lines.append(">")
        for issue in consistency_issues[:20]:
            lines.append(f"> - {issue}")
        if len(consistency_issues) > 20:
            lines.append(f"> - … and {len(consistency_issues) - 20} more")
    else:
        lines.append(
            "> ✅ **No consistency issues found.** "
            "Every unique real PII value maps to exactly one fake value."
        )

    lines += ["", "---", ""]

    # ── Ground-truth results (Mode 2) ─────────────────────────────────────
    if gt_results:
        lines += [
            "## 4. Ground-Truth Comparison",
            "",
            "| Metric | Value |",
            "|--------|-------|",
            f"| True Positives | {gt_results['tp']} |",
            f"| False Positives | {gt_results['fp']} |",
            f"| False Negatives | {gt_results['fn']} |",
            f"| Precision | **{_pct(gt_results['precision'])}** |",
            f"| Recall | **{_pct(gt_results['recall'])}** |",
            f"| F1 Score | **{_pct(gt_results['f1'])}** |",
            "",
            "### Per-Type (Ground Truth)",
            "",
            "| PII Type | TP | FP | FN | Precision | Recall |",
            "|----------|----|----|----|-----------|--------|",
        ]
        for t, m in sorted(gt_results["per_type"].items()):
            tp, fp, fn = m["tp"], m["fp"], m["fn"]
            prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            lines.append(f"| `{t}` | {tp} | {fp} | {fn} | {_pct(prec)} | {_pct(rec)} |")

        lines += ["", "---", ""]
        section_offset = 1
    else:
        section_offset = 0

    # ── Precision sample ─────────────────────────────────────────────────
    sec_num = 4 + section_offset
    lines += [
        f"## {sec_num}. Manual Precision Sample",
        "",
        f"A random sample of **{len(sample_rows)}** detected entities is listed below.  ",
        "Mark each row as **TP** (true positive) or **FP** (false positive) to estimate precision.",
        "",
        "| # | Detected Text | Type | Conf. | Context (±80 chars) |",
        "|---|--------------|------|-------|---------------------|",
    ]
    for i, row in enumerate(sample_rows, start=1):
        ctx = row["context"].replace("|", "\\|")
        if len(ctx) > 120:
            ctx = ctx[:117] + "…"
        lines.append(
            f"| {i} | `{row['text']}` | `{row['type']}` | {row['confidence']} | {ctx} |"
        )

    lines += ["", "---", ""]

    # ── Known Limitations ────────────────────────────────────────────────
    sec_num += 1
    lines += [
        f"## {sec_num}. Known Limitations",
        "",
        "### Expected False Positives",
        "",
        "- **City / State names as `ADDRESS`** — spaCy GPE entities include well-known  ",
        "  place names (e.g., *Mumbai*, *Maharashtra*) that are public information.",
        "- **Financial dates as `DOB`** — prospectus documents contain many dates  ",
        "  (filing dates, AGM dates). The post-processor filters these with keyword  ",
        "  guards, but some may slip through.",
        "- **Numeric sequences as `PHONE`** — certain STD codes or reference numbers  ",
        "  can superficially match 10-digit patterns.",
        "- **Financial figures as `PIN_CODE`** — 6-digit monetary values near non-address  ",
        "  text are filtered, but the heuristic window (50 chars) may miss edge cases.",
        "",
        "### Expected False Negatives",
        "",
        "- **PII split across table cells** — the handler processes each cell as an  ",
        "  independent text block; names spanning a row header and data cell are missed.",
        "- **Redacted-format PII** — if original text uses unusual spacing in PAN/CIN  ",
        "  (e.g., `AABCP 1234D`), the regex may not match.",
        "- **Director addresses in footnotes** — some addresses appear as references  ",
        "  without standard Indian address structure, reducing address recall.",
        "- **Uncommon name scripts** — spaCy `en_core_web_lg` may miss names written  ",
        "  in mixed Hindi-English transliteration.",
        "",
        "---",
        "",
    ]

    # ── Recommendations ──────────────────────────────────────────────────
    sec_num += 1
    tm_recall_val = tm_results["recall"] if tm_results else 0.0
    lines += [
        f"## {sec_num}. Recommendations",
        "",
        "| Priority | Recommendation |",
        "|----------|---------------|",
    ]
    if tm_recall_val < 0.95:
        lines.append(
            "| High | **Investigate leaked PII** — see leaked samples in Section 1; "
            "these are verbatim original strings still present in the redacted document. |"
        )
    lines += [
        "| Medium | **Label 100 spans** as ground truth and run Mode 2 (`--ground-truth`) "
        "to measure true Precision/Recall/F1. |",
        "| Medium | **Tighten PHONE regex** — reduce STD-code false positives by "
        "requiring adjacent context keywords (Tel., Ph., Mobile). |",
        "| Low | **Upgrade to `en_core_web_trf`** (transformer NER) for better Indian "
        "personal name detection and fewer COMPANY_NAME false positives. |",
        "| Low | **Expand address keywords** — add district names and Indian "
        "state capitals to improve PIN code context gating. |",
        "",
        "---",
        "",
        "*Report generated by the PII Redaction Evaluation Framework.*",
    ]

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Main orchestration
# ─────────────────────────────────────────────────────────────────────────────

def run_evaluation(
    original_path: str,
    redacted_path: str,
    mapping_path: str,
    output_path: str,
    gt_path: str | None,
    sample_size: int,
    seed: int,
) -> None:
    """Run the full evaluation pipeline and write the markdown report."""

    detector = PIIDetector()

    # ── Original document ─────────────────────────────────────────────────
    print(f"[SCAN] Scanning original document: {original_path}")
    orig_paras = _extract_all_text(original_path)
    orig_entities = _detect_all(orig_paras, detector)
    print(f"    >> {len(orig_entities)} entities detected in original")

    # ── Redacted document ─────────────────────────────────────────────────
    print(f"[SCAN] Scanning redacted document: {redacted_path}")
    red_paras = _extract_all_text(redacted_path)
    red_entities = _detect_all(red_paras, detector)
    print(f"    >> {len(red_entities)} residual detector hits in redacted")

    # ── Text-match recall (PRIMARY) ───────────────────────────────────────
    print("[MATCH] Running text-match recall evaluation...")
    tm_results = _evaluate_text_replacement(orig_entities, orig_paras, red_paras, original_path)
    print(f"    >> Unique PII texts : {tm_results['total_unique']}")
    print(f"    >> Redacted (gone)  : {tm_results['redacted_count']}")
    print(f"    >> Leaked (present) : {tm_results['leaked_count']}")
    print(f"    >> Text-Match Recall: {_pct(tm_results['recall'])}")

    # ── Mapping report ────────────────────────────────────────────────────
    print(f"[MAP] Parsing mapping report: {mapping_path}")
    mapping = _parse_mapping_report(mapping_path)
    consistency_issues = _check_consistency(mapping)
    print(f"    >> {len(mapping)} mappings, {len(consistency_issues)} consistency issue(s)")

    # ── Sample ────────────────────────────────────────────────────────────
    print(f"[SAMPLE] Sampling {sample_size} entities for manual precision review...")
    sample_rows = _sample_entities(orig_entities, orig_paras, sample_size, seed)

    # ── Ground truth (optional) ───────────────────────────────────────────
    gt_results: dict[str, Any] | None = None
    if gt_path and os.path.isfile(gt_path):
        print(f"[GT] Comparing against ground truth: {gt_path}")
        gt_results = _compare_ground_truth(orig_entities, gt_path)
        print(
            f"    >> Precision={_pct(gt_results['precision'])}  "
            f"Recall={_pct(gt_results['recall'])}  "
            f"F1={_pct(gt_results['f1'])}"
        )
    else:
        print("[INFO] No ground-truth file found -- skipping Mode 2 comparison.")

    # ── Write report ──────────────────────────────────────────────────────
    report_md = _build_report(
        original_path, redacted_path,
        orig_entities, red_entities,
        mapping, consistency_issues,
        sample_rows, gt_results,
        tm_results=tm_results,
    )

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(report_md)

    print(f"\n[DONE] Evaluation report written -> {output_path}")

    # Console summary — lead with text-match
    total_orig = len(orig_entities)
    total_red  = len(red_entities)
    residual_rate = total_red / total_orig if total_orig > 0 else 0.0
    print("\n" + "=" * 54)
    print("  EVALUATION SUMMARY")
    print("=" * 54)
    print(f"  [PRIMARY]  Text-Match Recall   : {_pct(tm_results['recall'])}")
    print(f"             Unique PII checked  : {tm_results['total_unique']}")
    print(f"             Successfully removed: {tm_results['redacted_count']}")
    print(f"             Leaked (verbatim)   : {tm_results['leaked_count']}")
    print("-" * 54)
    print(f"  [SECONDARY] Residual rate      : {_pct(residual_rate)}  (inflated by fake-PII hits)")
    print("-" * 54)
    print(f"  Unique mappings     : {len(mapping)}")
    print(f"  Consistency issues  : {len(consistency_issues)}")
    if gt_results:
        print("-" * 54)
        print(f"  Precision (GT)      : {_pct(gt_results['precision'])}")
        print(f"  Recall (GT)         : {_pct(gt_results['recall'])}")
        print(f"  F1 (GT)             : {_pct(gt_results['f1'])}")
    print("=" * 54 + "\n")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evaluate",
        description="Evaluate PII redaction quality — automated + optional ground-truth.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Examples:
              # Automated self-evaluation only
              python -m evaluation.evaluate

              # With ground-truth comparison
              python -m evaluation.evaluate --ground-truth evaluation/ground_truth.json
        """),
    )
    parser.add_argument(
        "--original", "-O",
        default="Red Herring Prospectus.docx",
        metavar="PATH",
        help="Path to the original (unredacted) .docx file.",
    )
    parser.add_argument(
        "--redacted", "-R",
        default="Red Herring Prospectus_redacted.docx",
        metavar="PATH",
        help="Path to the redacted .docx file produced by the pipeline.",
    )
    parser.add_argument(
        "--mapping", "-m",
        default="mapping_report.txt",
        metavar="PATH",
        help="Path to the mapping_report.txt produced by PIIReplacer.",
    )
    parser.add_argument(
        "--ground-truth", "-g",
        default=None,
        metavar="PATH",
        help="(Optional) Path to ground_truth.json for Mode 2 evaluation.",
    )
    parser.add_argument(
        "--output", "-o",
        default="evaluation/evaluation_report.md",
        metavar="PATH",
        help="Output path for the evaluation report (default: evaluation/evaluation_report.md).",
    )
    parser.add_argument(
        "--sample-size", "-n",
        type=int,
        default=50,
        metavar="INT",
        help="Number of entities to sample for manual precision review (default: 50).",
    )
    parser.add_argument(
        "--seed", "-s",
        type=int,
        default=42,
        metavar="INT",
        help="Random seed for sampling reproducibility (default: 42).",
    )
    return parser


if __name__ == "__main__":
    parser = _build_parser()
    args = parser.parse_args()

    # Validate required inputs
    for label, path in [("original", args.original), ("redacted", args.redacted)]:
        if not os.path.isfile(path):
            print(f"[ERROR] {label.capitalize()} file not found: '{path}'", file=sys.stderr)
            sys.exit(1)

    run_evaluation(
        original_path=args.original,
        redacted_path=args.redacted,
        mapping_path=args.mapping,
        output_path=args.output,
        gt_path=args.ground_truth,
        sample_size=args.sample_size,
        seed=args.seed,
    )
