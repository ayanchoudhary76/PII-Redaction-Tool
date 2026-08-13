# PII Redaction Tool

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![spaCy](https://img.shields.io/badge/spaCy-3.7%2B-09a3d5)](https://spacy.io/)
[![Faker](https://img.shields.io/badge/Faker-28.0%2B-brightgreen)](https://faker.readthedocs.io/)

A Python-based tool that detects and redacts **Personally Identifiable Information (PII)** from `.docx` documents, replacing each PII instance with a **realistic fake alternative** while preserving the original document formatting — tables, fonts, bold, italic, headers and all.

Built for the **Scaler AI Labs — Enterprise Data Assignment**.

---

## Overview

The tool operates in three stages:

```
.docx (original)
      │
      ▼
 DocxHandler ──► extract paragraphs, tables, headers/footers
      │
      ▼
 PIIDetector ──► hybrid regex + spaCy NER → list[PIIEntity]
      │
      ▼
 PIIReplacer ──► consistent Faker-backed fake values
      │
      ▼
 DocxHandler ──► write redacted .docx (formatting preserved)
      │
      ▼
.docx (redacted) + mapping_report.txt
```

---

## Approach

### 1. Regex-Based Detection — *High Precision*

Structured PII with well-defined formats is detected using compiled `regex` patterns:

| PII Type | Pattern Description |
|----------|---------------------|
| `EMAIL` | `local@domain.tld` |
| `PHONE` | Indian mobile (`+91`, 10-digit 6-9xxx), landlines with STD codes |
| `SSN` | `NNN-NN-NNNN` (US format) |
| `CREDIT_CARD` | 16-digit groups separated by space/dash |
| `IP_ADDRESS` | IPv4 dotted-decimal |
| `CIN` | `[UL]NNNNNSSYYYYTTTNNNNNN` (Indian corporate identity) |
| `PAN` | `AAAPANNNN A` (Indian tax ID) |
| `URL` | `http://`, `https://`, `www.` prefixed |
| `PIN_CODE` | Indian 6-digit postal codes |

### 2. NER-Based Detection — *High Recall*

spaCy's `en_core_web_sm` (or `en_core_web_lg` for better accuracy) Named Entity Recognition pipeline catches unstructured PII:

| spaCy Label | Mapped PII Type | Confidence |
|-------------|-----------------|------------|
| `PERSON` | `PERSON_NAME` | 0.85 → 0.95 (multi-word) |
| `ORG` | `COMPANY_NAME` | 0.80 |
| `GPE`, `LOC`, `FAC` | `ADDRESS` | 0.70 |
| `DATE` | `DOB` | 0.50 (post-filtered) |

### 3. Context-Aware Filtering — *Reduce False Positives*

Raw detections are filtered through several heuristics before final output:

- **Financial context guard** — numbers surrounded by `₹`, `Rs`, `crore`, `lakh`, `million`, `shares` are excluded from `CREDIT_CARD` and `PIN_CODE` detection
- **Regulatory body exclusion** — `SEBI`, `RBI`, `NSE`, `BSE`, `MCA`, `NSDL`, `CDSL`, `Reserve Bank of India`, etc. are never redacted; they are public institutions, not PII
- **DOB keyword gate** — dates are only classified as `DOB` if they appear within 100 characters of `born`, `birth`, `DOB`, `age`, `date of birth`
- **PIN code address gate** — 6-digit numbers are only treated as PIN codes if near address-context words (`District`, `Road`, `Taluka`, `Village`, `Floor`, city names, etc.)
- **Overlap resolution** — when two detections overlap, the longer / higher-confidence match wins

### 4. Consistent Fake Replacement — *Coherent Redacted Document*

The `PIIReplacer` uses the [Faker](https://faker.readthedocs.io/) library with `en_IN` + `en_US` locales and guarantees:

- **Determinism**: same real value → same fake value, always (seeded RNG + in-memory mapping dict)
- **Case mirroring**: `KUSHAL HEGDE` → `JAMES MITCHELL` (ALL CAPS preserved)
- **Format preservation**: `+91 98765 43210` → `+91 87234 65901` (format preserved)
- **Name-email linkage**: if an email local part matches a known person's name, the fake email derives from that person's fake name
- **Structural validity**: fake CIN/PAN follow the real format rules; fake company names preserve `Limited` / `Pvt. Ltd.` suffixes

### 5. Format-Preserving Write

`DocxHandler` works at the **run level** inside python-docx, splitting replacements back across runs to ensure bold/italic/font attributes are never disturbed.

---

## PII Types Detected

| # | PII Type | Detection Method | Example |
|---|----------|-----------------|---------|
| 1 | `PERSON_NAME` | spaCy NER | Kushal Hegde |
| 2 | `EMAIL` | Regex | kushal@company.com |
| 3 | `PHONE` | Regex | +91 98765 43210 |
| 4 | `COMPANY_NAME` | spaCy NER | Acme Technologies Private Limited |
| 5 | `ADDRESS` | spaCy NER + heuristics | 4th Floor, Tower B, Pune 411001 |
| 6 | `SSN` | Regex | 123-45-6789 |
| 7 | `CREDIT_CARD` | Regex | 4111 1111 1111 1111 |
| 8 | `DOB` | spaCy NER + keyword gate | 15 March 1985 |
| 9 | `IP_ADDRESS` | Regex | 192.168.1.100 |
| 10 | `CIN` | Regex | U74999MH2010PTC123456 |
| 11 | `DIN` | Regex | 01234567 |
| 12 | `PAN` | Regex | AABCP1234C |
| 13 | `URL` | Regex | https://www.company.com |
| 14 | `PIN_CODE` | Regex + address context | 411 001 |

---

## Quick Start

```bash
# 1. Clone and setup
git clone <repo-url>
cd scalerAIProject
pip install -r requirements.txt

# Download spaCy model (choose one)
python -m spacy download en_core_web_sm          # fast, good enough
python -m spacy download en_core_web_lg          # slower, better name detection

# 2. Run redaction (defaults to "Red Herring Prospectus.docx")
python -m src.main

# Or specify paths explicitly
python -m src.main \
  -i "Red Herring Prospectus.docx" \
  -o "Red Herring Prospectus_redacted.docx" \
  -s 42

# 3. Run evaluation
python -m evaluation.evaluate

# Optional: provide ground truth for Mode 2 (Precision/Recall/F1)
python -m evaluation.evaluate --ground-truth evaluation/ground_truth.json
```

---

## Results

Tested on the Red Herring Prospectus (KSH International Limited, ~370KB, 4,686 text blocks).

### Detection Summary
| PII Type | Detected |
|----------|----------|
| Company Names | 1,944 |
| Person Names | 728 |
| Addresses | 385 |
| Email Addresses | 69 |
| URLs | 59 |
| Dates of Birth | 55 |
| Phone Numbers | 49 |
| CIN Numbers | 9 |
| PIN Codes | 1 |
| **Total** | **3,299** |

### Evaluation Metrics
| Metric | Value |
|--------|-------|
| **Text-Match Recall** | **92.7%** |
| Unique PII values mapped | 641 |
| Mapping consistency | 100% (0 issues) |
| Processing time | ~31 seconds |

> **Text-Match Recall** measures what percentage of original PII strings are completely absent from the redacted document. Of 1,501 unique PII strings, 1,392 were successfully removed. The remaining 109 (7.3%) are mostly short common strings (city names, single-word fragments) that also appear in non-PII contexts.

For the full evaluation report with per-type breakdown, precision samples, and known limitations, see [evaluation/evaluation_report.md](evaluation/evaluation_report.md).

---

## Project Structure

```
scalerAIProject/
│
├── src/
│   ├── __init__.py              # Package marker
│   ├── entity_types.py          # PIIType enum + PIIEntity dataclass
│   ├── config.py                # Regex patterns, regulatory body lists, context words
│   ├── docx_handler.py          # Read/write .docx, run-level text manipulation
│   ├── pii_detector.py          # Hybrid regex + NER detection engine
│   ├── pii_replacer.py          # Consistent Faker-backed fake data generator
│   └── main.py                  # Pipeline orchestrator + CLI entry point
│
├── evaluation/
│   ├── __init__.py              # Package marker
│   ├── evaluate.py              # Evaluation framework (self-eval + ground truth)
│   ├── ground_truth.json        # (Optional) labelled spans for Mode 2
│   └── evaluation_report.md     # Generated evaluation report (committed)
│
├── Red Herring Prospectus.docx          # Input document
├── Red Herring Prospectus_redacted.docx # Redacted output (committed deliverable)
├── mapping_report.txt                   # Real→fake PII mapping log (committed)
├── requirements.txt                     # Python dependencies
└── README.md                            # This file
```

---

## CLI Reference

### `python -m src.main`

| Flag | Short | Default | Description |
|------|-------|---------|-------------|
| `--input` | `-i` | `Red Herring Prospectus.docx` | Input `.docx` path |
| `--output` | `-o` | `Red Herring Prospectus_redacted.docx` | Output `.docx` path |
| `--seed` | `-s` | `42` | RNG seed (for reproducibility) |

### `python -m evaluation.evaluate`

| Flag | Short | Default | Description |
|------|-------|---------|-------------|
| `--original` | `-O` | `Red Herring Prospectus.docx` | Original `.docx` |
| `--redacted` | `-R` | `Red Herring Prospectus_redacted.docx` | Redacted `.docx` |
| `--mapping` | `-m` | `mapping_report.txt` | Mapping report from replacer |
| `--ground-truth` | `-g` | *(none)* | Optional GT JSON for Mode 2 |
| `--output` | `-o` | `evaluation/evaluation_report.md` | Report output path |
| `--sample-size` | `-n` | `50` | Entities to sample for manual review |
| `--seed` | `-s` | `42` | RNG seed for sample reproducibility |

---

## How to Extend

### Adding a New PII Type

**Step 1** — Add to `PIIType` enum in `src/entity_types.py`:
```python
class PIIType(Enum):
    ...
    PASSPORT_NUMBER = auto()   # ← add here
```

**Step 2** — Add detection in `src/config.py` (regex) or `src/pii_detector.py` (NER mapping):
```python
# config.py — for structured formats
REGEX_PATTERNS[PIIType.PASSPORT_NUMBER] = regex.compile(r'[A-Z]{1}[0-9]{7}')
```

**Step 3** — Add a fake generator in `src/pii_replacer.py`:
```python
# In PIIReplacer._generate() dispatch dict:
PIIType.PASSPORT_NUMBER: self._fake_passport,

# Add the method:
def _fake_passport(self, real: str) -> str:
    letter = random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")
    digits = "".join(random.choices("0123456789", k=7))
    return f"{letter}{digits}"
```

That's it — the pipeline automatically picks it up on the next run.

---

## Tradeoffs & Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Regex + NER hybrid** | Regex gives near-100% precision for structured formats (emails, PAN, CIN) but can't detect names. NER catches unstructured PII but has false positives. Combining both maximises coverage. |
| **Regulatory bodies excluded** | `SEBI`, `RBI`, `NSE`, `BSE` etc. are public institutions — redacting them would destroy document readability and usefulness. |
| **DOB keyword gate** | Indian financial prospectuses contain hundreds of dates (filing, AGM, allotment). Without the gate, `DOB` recall would be near 0 and FPs would dominate. |
| **Recall over precision** | Missing PII (false negative) is a more serious privacy failure than over-redacting (false positive). Thresholds are tuned accordingly. |
| **spaCy `en_core_web_sm` default** | Smaller model for portability; `en_core_web_lg` or transformer models can be swapped in with zero code changes. |
| **Run-level text replacement** | Replacing at the full-paragraph string level would destroy formatting. Operating at individual run objects preserves every bold/italic/font attribute. |
| **Seeded Faker** | Using a fixed seed makes the redaction 100% reproducible — the same input always produces the same output, which is important for audit trails. |

---

## Known Limitations

### False Positives (may over-redact)

- **City/state names as `ADDRESS`** — spaCy GPE entities include public place names (`Mumbai`, `Maharashtra`) that are arguably not PII in an institutional document
- **Financial dates** — despite the keyword gate, some prospectus dates near descriptive text can trigger `DOB`
- **Short numeric sequences** — certain STD codes or reference numbers can superficially match 10-digit `PHONE` patterns

### False Negatives (may under-redact)

- **PII spanning table cell boundaries** — each cell is processed independently; a name split across two adjacent cells will be missed
- **Names in uncommon transliteration** — mixed Hindi-English transliterations may not be recognised by the English NER model
- **Addresses without standard structure keywords** — addresses in footnotes or unusual formats may escape address heuristics

---

## Evaluation

The evaluation framework (`evaluation/evaluate.py`) provides three modes:

1. **Text-Match Recall (primary, automated)** — directly checks whether each original PII string still appears verbatim in the redacted document. Immune to the "fake-data-looks-like-PII" problem that inflates residual-detector counts. **Achieved: 92.7%** on the test document.

2. **Residual entity scan (secondary)** — re-runs the detector on both documents and compares entity counts. Useful signal, but inflated because realistic fake replacements also trigger the detector. Shown as a secondary metric in the report.

3. **Ground-truth comparison (optional)** — if `evaluation/ground_truth.json` exists (labelled span annotations), true Precision, Recall, and F1 are computed using ≥50% span-overlap matching.

See [`evaluation/evaluation_report.md`](evaluation/evaluation_report.md) for the full report.

```bash
python -m evaluation.evaluate
```

---

## Dependencies

| Package | Version | Purpose |
|---------|---------|---------|
| `spacy` | ≥ 3.7 | Named Entity Recognition |
| `python-docx` | ≥ 1.1 | Read/write `.docx` files |
| `faker` | ≥ 28.0 | Realistic fake data generation |
| `regex` | latest | Advanced regex (Unicode, overlapping matches) |

---

*Built with Python 3.10+ · spaCy · Faker · python-docx*
