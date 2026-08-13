"""
main.py
-------
Main pipeline entry point for the PII Redaction Tool.

Orchestrates: DocxHandler → PIIDetector → PIIReplacer → DocxHandler (write)

Usage:
    python -m src.main --input "Red Herring Prospectus.docx" --output out_redacted.docx
    python -m src.main -i input.docx -o output.docx -s 99
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import defaultdict
from typing import Any

from .docx_handler import DocxHandler
from .entity_types import PIIEntity, PIIType
from .pii_detector import PIIDetector
from .pii_replacer import PIIReplacer


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

# spaCy's default max length; we chunk anything bigger than this
_SPACY_MAX_CHARS = 100_000

# Progress bar width (characters)
_BAR_WIDTH = 40


# ─────────────────────────────────────────────────────────────────────────────
# Progress bar (zero external dependencies)
# ─────────────────────────────────────────────────────────────────────────────

def _print_progress(current: int, total: int, prefix: str = "Progress") -> None:
    """Print an in-place ASCII progress bar to stdout."""
    if total == 0:
        return
    pct = current / total
    filled = int(_BAR_WIDTH * pct)
    bar = "#" * filled + "." * (_BAR_WIDTH - filled)
    print(f"\r{prefix}: |{bar}| {current}/{total} ({pct:.0%})", end="", flush=True)
    if current >= total:
        print()  # final newline


# ─────────────────────────────────────────────────────────────────────────────
# Chunk-aware detection (handles spaCy max-length limit)
# ─────────────────────────────────────────────────────────────────────────────

def _detect_in_chunks(
    detector: PIIDetector,
    text: str,
    chunk_size: int = _SPACY_MAX_CHARS,
) -> list[PIIEntity]:
    """
    Run PIIDetector on *text* in chunks if it exceeds *chunk_size* characters.

    Entity offsets are adjusted so they remain relative to the full *text*.

    Parameters
    ----------
    detector:   PIIDetector instance.
    text:       Full paragraph / cell text.
    chunk_size: Maximum characters per NLP pass.

    Returns
    -------
    Combined, offset-corrected list of PIIEntity objects.
    """
    if len(text) <= chunk_size:
        return detector.detect(text)

    entities: list[PIIEntity] = []
    offset = 0

    while offset < len(text):
        chunk = text[offset : offset + chunk_size]

        # Prefer to split on whitespace so we don't cut mid-token
        if offset + chunk_size < len(text):
            last_ws = chunk.rfind(" ")
            if last_ws > chunk_size // 2:
                chunk = chunk[:last_ws]

        chunk_entities = detector.detect(chunk)

        # Shift every entity's span by the current offset
        for ent in chunk_entities:
            entities.append(
                PIIEntity(
                    text=ent.text,
                    pii_type=ent.pii_type,
                    start=ent.start + offset,
                    end=ent.end + offset,
                    confidence=ent.confidence,
                )
            )

        offset += len(chunk)

    return entities


# ─────────────────────────────────────────────────────────────────────────────
# Core orchestration
# ─────────────────────────────────────────────────────────────────────────────

def run_redaction(
    input_path: str,
    output_path: str,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Run the full PII redaction pipeline on a .docx file.

    Parameters
    ----------
    input_path:  Absolute or relative path to the source .docx file.
    output_path: Path where the redacted .docx will be written.
    seed:        Random seed passed to PIIReplacer for reproducibility.

    Returns
    -------
    A summary dictionary with keys:
        total_paragraphs    – number of text blocks processed
        total_entities_found – total PII entities detected
        entities_by_type    – {PIIType.name: count}
        output_path         – resolved output file path
        mapping_report_path – path to the saved mapping report
    """
    pipeline_start = time.perf_counter()

    # ── 1. Initialise ─────────────────────────────────────────────────────
    print("\n[INIT] Initialising components...")
    handler = DocxHandler()
    detector = PIIDetector()
    replacer = PIIReplacer(seed=seed)
    print("    >> DocxHandler, PIIDetector, PIIReplacer ready")

    # ── 2. Read document ──────────────────────────────────────────────────
    print(f"\n[READ] Reading document: {input_path}")
    para_dicts = handler.read_docx(input_path)
    total = len(para_dicts)
    print(f"    >> Read {total} text block(s) from document")

    # ── 3. Detect & Replace ───────────────────────────────────────────────
    print("\n[SCAN] Detecting and replacing PII...")
    replacements_map: dict[str, list[tuple[int, int, str]]] = {}
    entities_by_type: dict[str, int] = defaultdict(int)
    total_entities = 0

    for idx, para_dict in enumerate(para_dicts, start=1):
        full_text: str = para_dict["full_text"]

        if not full_text.strip():
            _print_progress(idx, total, prefix="    Scanning")
            continue

        # Detect (chunk-aware to respect spaCy limits)
        entities = _detect_in_chunks(detector, full_text)

        if entities:
            span_replacements: list[tuple[int, int, str]] = []
            for entity in entities:
                fake_value = replacer.replace(entity)
                span_replacements.append((entity.start, entity.end, fake_value))
                entities_by_type[entity.pii_type.name] += 1
                total_entities += 1

            # A paragraph may appear more than once in the doc (e.g. repeated
            # headers). Accumulate rather than overwrite to avoid gaps.
            if full_text in replacements_map:
                replacements_map[full_text].extend(span_replacements)
            else:
                replacements_map[full_text] = span_replacements

        # Progress update every 100 blocks, and always at the end
        if idx % 100 == 0 or idx == total:
            _print_progress(idx, total, prefix="    Scanning")

    print(f"\n    >> Found {total_entities} PII entity/entities across "
          f"{len(replacements_map)} text block(s)")

    # ── 4. Write redacted document ─────────────────────────────────────────
    print(f"\n[WRITE] Writing redacted document -> {output_path}")
    handler.write_redacted_docx(output_path, input_path, replacements_map)
    print("    >> Redacted document saved")

    # ── 5. Save mapping report ─────────────────────────────────────────────
    report_dir = os.path.dirname(os.path.abspath(output_path))
    mapping_report_path = os.path.join(report_dir, "mapping_report.txt")
    report_text = replacer.get_mapping_report()
    with open(mapping_report_path, "w", encoding="utf-8") as fh:
        fh.write(report_text)
    print(f"    >> Mapping report saved -> {mapping_report_path}")

    elapsed = time.perf_counter() - pipeline_start
    print(f"\n[TIME] Total time: {elapsed:.1f}s")

    return {
        "total_paragraphs": total,
        "total_entities_found": total_entities,
        "entities_by_type": dict(entities_by_type),
        "output_path": os.path.abspath(output_path),
        "mapping_report_path": mapping_report_path,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Summary printer
# ─────────────────────────────────────────────────────────────────────────────

def _print_summary(summary: dict[str, Any]) -> None:
    """Pretty-print the final summary table."""
    sep = "-" * 46
    print("\n" + "=" * 46)
    print("  PII REDACTION SUMMARY")
    print("=" * 46)
    print(f"  Input paragraphs  : {summary['total_paragraphs']:>6}")
    print(f"  Total PII found   : {summary['total_entities_found']:>6}")
    print(sep)
    print(f"  {'Entity Type':<22} {'Count':>6}")
    print(sep)

    by_type: dict[str, int] = summary.get("entities_by_type", {})
    if by_type:
        for pii_name, count in sorted(by_type.items(), key=lambda x: -x[1]):
            print(f"  {pii_name:<22} {count:>6}")
    else:
        print("  (no PII detected)")

    print(sep)
    print(f"  Output  : {summary['output_path']}")
    print(f"  Report  : {summary['mapping_report_path']}")
    print("=" * 46 + "\n")


# ─────────────────────────────────────────────────────────────────────────────
# CLI entry point
# ─────────────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pii_redact",
        description="Redact PII from a .docx file, replacing each entity with "
                    "a realistic fake alternative.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python -m src.main -i prospectus.docx -o prospectus_clean.docx\n"
            "  python -m src.main --input doc.docx --output out.docx --seed 7"
        ),
    )
    parser.add_argument(
        "-i", "--input",
        default="Red Herring Prospectus.docx",
        metavar="PATH",
        help="Path to the source .docx file "
             "(default: 'Red Herring Prospectus.docx')",
    )
    parser.add_argument(
        "-o", "--output",
        default="Red Herring Prospectus_redacted.docx",
        metavar="PATH",
        help="Path for the redacted output .docx "
             "(default: 'Red Herring Prospectus_redacted.docx')",
    )
    parser.add_argument(
        "-s", "--seed",
        type=int,
        default=42,
        metavar="INT",
        help="Random seed for reproducible fake data generation (default: 42)",
    )
    return parser


if __name__ == "__main__":
    parser = _build_parser()
    args = parser.parse_args()

    # Validate input file
    if not os.path.isfile(args.input):
        print(f"[ERROR] Input file not found: '{args.input}'", file=sys.stderr)
        print("    Hint: run from the project root directory, or pass the full path with -i",
              file=sys.stderr)
        sys.exit(1)

    # Ensure output directory exists
    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)

    print("=" * 46)
    print("  PII REDACTION TOOL")
    print("=" * 46)
    print(f"  Input  : {args.input}")
    print(f"  Output : {args.output}")
    print(f"  Seed   : {args.seed}")

    try:
        summary = run_redaction(
            input_path=args.input,
            output_path=args.output,
            seed=args.seed,
        )
    except FileNotFoundError as exc:
        print(f"\n[ERROR] File error: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print(f"\n[ERROR] Unexpected error: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(2)

    _print_summary(summary)
