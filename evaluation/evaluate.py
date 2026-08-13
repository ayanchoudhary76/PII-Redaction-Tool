"""
evaluate.py
-----------
Evaluation framework for the PII Redaction Tool.

Two modes:
  1. Self-evaluation (automated) — no ground truth needed.
     Compares original vs. redacted document using the detector itself.
  2. Ground-truth comparison (optional) — if evaluation/ground_truth.json exists,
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

    Expected line format:   'real_value'   → 'fake_value'
    Returns {real: fake}.
    """
    mapping: dict[str, str] = {}
    if not os.path.isfile(mapping_path):
        return mapping
    with open(mapping_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if " → " not in line:
                continue
            parts = line.split(" → ", maxsplit=1)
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
        "| Metric | Value |",
        "|--------|-------|",
        f"| PII entities in original | **{total_orig}** |",
        f"| Residual PII in redacted | **{total_red}** |",
        f"| Residual PII rate | **{_pct(residual_rate)}** |",
        f"| Estimated redaction recall | **{_pct(est_recall)}** |",
        f"| Unique real→fake mappings | **{len(mapping)}** |",
        f"| Consistency issues found | **{len(consistency_issues)}** |",
        "",
        "> **Estimated Recall** = 1 − (entities found in redacted ÷ entities found in original).  ",
        "> A value close to 100 % means nearly all PII was replaced.  ",
        "> This is a *lower-bound* estimate — the detector may miss some PII in both documents equally.",
        "",
        "---",
        "",
    ]

    # ── Per-type breakdown ───────────────────────────────────────────────
    lines += [
        "## 2. Per-Type Breakdown",
        "",
        "| PII Type | Original | Residual | Redaction Rate | Status |",
        "|----------|----------|----------|---------------|--------|",
    ]
    for t in all_types:
        o = orig_counts.get(t, 0)
        r = red_counts.get(t, 0)
        rate = (1 - r / o) if o > 0 else 1.0
        status = "✅" if rate >= 0.95 else ("⚠️" if rate >= 0.80 else "❌")
        lines.append(f"| `{t}` | {o} | {r} | {_pct(rate)} | {status} |")

    # Flag expected-zero types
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
    lines += [
        f"## {sec_num}. Recommendations",
        "",
        "| Priority | Recommendation |",
        "|----------|---------------|",
        "| 🔴 High | **Label 200 spans** as ground truth and run Mode 2 to get real F1 scores. |",
        "| 🔴 High | **Review residual PII** — open the redacted doc and search for known director names. |",
        "| 🟠 Medium | **Add DIN detection** — 8-digit director IDs are currently regex-only; add context filter. |",
        "| 🟠 Medium | **Tighten PHONE regex** — reduce STD-code false positives by requiring context (tel., ph., mobile). |",
        "| 🟡 Low | **Expand address heuristics** — add more Indian city names to the address-context keyword list. |",
        "| 🟡 Low | **Use `en_core_web_trf`** (transformer model) for higher NER accuracy on Indian names. |",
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
    print(f"    >> {len(red_entities)} residual entities detected in redacted")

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
    )

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(report_md)

    print(f"\n[DONE] Evaluation report written -> {output_path}")

    # Quick console summary
    total_orig = len(orig_entities)
    total_red = len(red_entities)
    residual_rate = total_red / total_orig if total_orig > 0 else 0.0
    print("\n" + "=" * 50)
    print("  EVALUATION SUMMARY")
    print("=" * 50)
    print(f"  Original entities   : {total_orig}")
    print(f"  Residual entities   : {total_red}")
    print(f"  Residual rate       : {_pct(residual_rate)}")
    print(f"  Est. recall         : {_pct(1 - residual_rate)}")
    print(f"  Unique mappings     : {len(mapping)}")
    print(f"  Consistency issues  : {len(consistency_issues)}")
    if gt_results:
        print(f"  Precision (GT)      : {_pct(gt_results['precision'])}")
        print(f"  Recall (GT)         : {_pct(gt_results['recall'])}")
        print(f"  F1 (GT)             : {_pct(gt_results['f1'])}")
    print("=" * 50 + "\n")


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
