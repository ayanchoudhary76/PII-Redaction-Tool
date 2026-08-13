"""
streamlit_app.py
----------------
Streamlit web interface for the PII Redaction Tool.
Run locally:  streamlit run streamlit_app.py
Deploy to:    https://streamlit.io/cloud
"""

import os
import sys
import tempfile
import traceback
from collections import defaultdict

import streamlit as st

# Ensure project root is on sys.path regardless of where Streamlit launches from
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.docx_handler import DocxHandler
from src.entity_types import PIIType
from src.pii_detector import PIIDetector
from src.pii_replacer import PIIReplacer

# ── Page config ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="PII Redaction Tool",
    page_icon="🔒",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS — minimal polish on top of the dark theme ─────────────────────

st.markdown(
    """
    <style>
    /* Tighten metric blocks */
    [data-testid="metric-container"] {
        background: #1e2130;
        border: 1px solid #2e3250;
        border-radius: 8px;
        padding: 10px 14px;
    }
    /* Download button accent */
    .stDownloadButton > button {
        background: linear-gradient(135deg, #ff4b4b, #c0392b);
        border: none;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("🔒 PII Redaction Tool")
    st.markdown(
        """
        **Approach:** Hybrid Regex + NER (spaCy)

        **PII Types Detected:**
        - Person Names
        - Email Addresses
        - Phone Numbers
        - Company Names
        - Physical Addresses
        - Dates of Birth
        - CIN / PAN / DIN
        - URLs, IP Addresses
        - SSN, Credit Cards
        - PIN Codes
        """
    )

    st.markdown("---")

    seed = st.number_input(
        "Random Seed",
        value=42,
        min_value=0,
        help="Controls fake data generation — same seed always produces the same replacements.",
    )

    st.markdown("---")
    st.markdown("Built by **Ayan Choudhary**")
    st.markdown(
        "[GitHub Repo](https://github.com/ayanchoudhary76/PII-Redaction-Tool)",
        unsafe_allow_html=False,
    )

# ── Header ────────────────────────────────────────────────────────────────────

st.title("🔒 PII Redaction Tool")
st.markdown(
    "Upload a `.docx` document and get a redacted version with all PII replaced by "
    "**realistic fake alternatives** — names, emails, phones, company names, addresses and more."
)

# ── File uploader ─────────────────────────────────────────────────────────────

uploaded_file = st.file_uploader(
    "Upload a .docx file",
    type=["docx"],
    help="Maximum 50 MB. Tables, headers and footnotes are all processed.",
)

# ── Main action ───────────────────────────────────────────────────────────────

if uploaded_file is not None:
    st.markdown(f"**File:** `{uploaded_file.name}` ({uploaded_file.size / 1024:.1f} KB)")

    if st.button("🚀 Redact PII", type="primary", use_container_width=True):

        # ── Write uploaded bytes to a temp file ──────────────────────────────
        with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp_in:
            tmp_in.write(uploaded_file.read())
            input_path = tmp_in.name

        output_path = input_path.replace(".docx", "_redacted.docx")

        try:
            progress_bar = st.progress(0, text="Initialising components…")

            # Step 1 — Initialise
            handler = DocxHandler()
            detector = PIIDetector()
            replacer = PIIReplacer(seed=int(seed))
            progress_bar.progress(10, text="Reading document…")

            # Step 2 — Read
            para_dicts = handler.read_docx(input_path)
            total = len(para_dicts)
            progress_bar.progress(20, text=f"Read {total} text blocks. Detecting PII…")

            # Step 3 — Detect & replace
            replacements_map: dict[str, list[tuple[int, int, str]]] = {}
            entities_by_type: dict[str, int] = defaultdict(int)
            total_entities = 0

            for idx, para_dict in enumerate(para_dicts, start=1):
                full_text = para_dict["full_text"]
                if not full_text.strip():
                    continue

                entities = detector.detect(full_text)
                if entities:
                    span_replacements: list[tuple[int, int, str]] = []
                    for entity in entities:
                        fake_value = replacer.replace(entity)
                        span_replacements.append((entity.start, entity.end, fake_value))
                        entities_by_type[entity.pii_type.name] += 1
                        total_entities += 1

                    if full_text in replacements_map:
                        replacements_map[full_text].extend(span_replacements)
                    else:
                        replacements_map[full_text] = span_replacements

                if idx % 50 == 0 or idx == total:
                    pct = 20 + int(60 * idx / total)
                    progress_bar.progress(pct, text=f"Scanning… {idx}/{total} blocks")

            progress_bar.progress(85, text="Writing redacted document…")

            # Step 4 — Write
            handler.write_redacted_docx(output_path, input_path, replacements_map)
            progress_bar.progress(100, text="Done!")

            # ── Results ──────────────────────────────────────────────────────

            st.success(
                f"Redacted **{total_entities}** PII entities across "
                f"**{len(replacements_map)}** text blocks."
            )

            col1, col2 = st.columns([1, 2])

            with col1:
                st.subheader("Detection Summary")
                summary_data = sorted(entities_by_type.items(), key=lambda x: -x[1])
                for pii_type, count in summary_data:
                    label = pii_type.replace("_", " ").title()
                    st.metric(label, count)

            with col2:
                st.subheader("Real → Fake Mapping Log")
                report = replacer.get_mapping_report()
                st.text_area(
                    "Every unique original PII value and its replacement",
                    report,
                    height=420,
                )

            # ── Download button ───────────────────────────────────────────────
            st.markdown("---")
            with open(output_path, "rb") as f:
                redacted_bytes = f.read()

            st.download_button(
                label="📥 Download Redacted Document",
                data=redacted_bytes,
                file_name=uploaded_file.name.replace(".docx", "_redacted.docx"),
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
                use_container_width=True,
            )

        except Exception as exc:
            st.error(f"An error occurred: {exc}")
            st.code(traceback.format_exc())

        finally:
            # Clean up temp files
            for path in (input_path, output_path):
                if os.path.exists(path):
                    try:
                        os.unlink(path)
                    except OSError:
                        pass

# ── Landing state (no file uploaded) ─────────────────────────────────────────

else:
    st.info(
        "👆 Upload a `.docx` file above to get started. "
        "The tool will detect and replace all PII with realistic-looking fake alternatives."
    )

    st.markdown("---")
    st.subheader("How it works")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("### 1️⃣ Upload")
        st.markdown(
            "Drop any `.docx` file — financial reports, CVs, contracts. "
            "Tables, headers and footnotes are all processed."
        )
    with c2:
        st.markdown("### 2️⃣ Detect")
        st.markdown(
            "A **hybrid engine** combines compiled regex patterns (emails, phones, "
            "CIN, PAN) with spaCy NER (names, companies, addresses)."
        )
    with c3:
        st.markdown("### 3️⃣ Download")
        st.markdown(
            "Get a redacted `.docx` with **identical formatting** — fonts, bold, "
            "italic, tables — all preserved. Same PII → same fake, always."
        )

    st.markdown("---")
    st.subheader("Example replacements")
    st.table(
        {
            "Original PII": [
                "Kushal Hegde",
                "kushal@company.com",
                "+91 98765 43210",
                "Acme Technologies Pvt. Ltd.",
                "4th Floor, Tower B, Pune 411 045",
                "U74999MH2010PTC123456",
            ],
            "Fake Replacement": [
                "James Mitchell",
                "james.mitchell@example.com",
                "+91 87234 65901",
                "Greystone Partners Pvt. Ltd.",
                "12 Harbour View Road, Navi Mumbai 400 614",
                "L24567KA2015PLC987654",
            ],
            "PII Type": [
                "PERSON_NAME",
                "EMAIL",
                "PHONE",
                "COMPANY_NAME",
                "ADDRESS",
                "CIN",
            ],
        }
    )
