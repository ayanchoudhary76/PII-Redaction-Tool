"""
pii_detector.py
---------------
Hybrid PII detection engine: regex patterns + spaCy NER + address heuristics.

Detection pipeline:
  1. _detect_regex   – structured PII via compiled patterns from config
  2. _detect_ner     – unstructured PII via spaCy NER
  3. _detect_din     – context-gated DIN (8-digit Director ID)
  4. _detect_addresses – PIN code + address-keyword heuristics
  5. _resolve_overlaps – longest / highest-confidence match wins
  6. _post_process   – remove residual false positives
"""

import warnings
import regex
import spacy
from typing import List

from .entity_types import PIIType, PIIEntity
from .config import (
    REGEX_PATTERNS,
    REGULATORY_BODIES,
    FINANCIAL_NUMBER_CONTEXT,
    ADDRESS_KEYWORDS,
    DIN_CONTEXT_KEYWORDS,
    LEGAL_FINANCIAL_TERMS,
)


class PIIDetector:
    """
    Hybrid PII detection engine combining regex and NLP (spaCy).
    """

    def __init__(self):
        # ── spaCy model ────────────────────────────────────────────────────
        try:
            self.nlp = spacy.load('en_core_web_lg')
        except OSError:
            try:
                self.nlp = spacy.load('en_core_web_sm')
                warnings.warn(
                    "en_core_web_lg not found. Loaded en_core_web_sm as fallback."
                )
            except OSError:
                raise RuntimeError(
                    "No spaCy model found. Run: "
                    "python -m spacy download en_core_web_sm"
                )

        self.regex_patterns = REGEX_PATTERNS
        self.regulatory_bodies = [rb.lower() for rb in REGULATORY_BODIES]
        self.financial_context = [fc.lower() for fc in FINANCIAL_NUMBER_CONTEXT]
        self.address_keywords = ADDRESS_KEYWORDS
        self.din_context_keywords = DIN_CONTEXT_KEYWORDS
        self.legal_financial_terms = LEGAL_FINANCIAL_TERMS
        self.stopwords = set(spacy.lang.en.stop_words.STOP_WORDS)
        self.dob_keywords = ['born', 'birth', 'dob', 'age', 'date of birth']

        # Compiled pattern for CIN — used to check if a PHONE match is embedded
        self._cin_re = REGEX_PATTERNS[PIIType.CIN]
        self._pan_re = REGEX_PATTERNS[PIIType.PAN]

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def detect(self, text: str) -> List[PIIEntity]:
        """
        Run all sub-detectors, merge results, resolve overlaps, post-process.
        Returns a deduplicated, start-position-sorted list of PIIEntity objects.
        """
        if not text or not text.strip():
            return []

        entities: List[PIIEntity] = []
        entities.extend(self._detect_regex(text))
        entities.extend(self._detect_ner(text))
        entities.extend(self._detect_din(text))
        entities.extend(self._detect_addresses(text))

        entities = self._resolve_overlaps(entities)
        entities = self._post_process(entities, text)
        entities.sort(key=lambda e: e.start)
        return entities

    # ------------------------------------------------------------------ #
    #  Context helpers                                                     #
    # ------------------------------------------------------------------ #

    def _is_financial_context(
        self, text: str, start: int, end: int, window: int = 50
    ) -> bool:
        """Return True if the span is surrounded by financial keywords."""
        ctx = text[max(0, start - window): min(len(text), end + window)].lower()
        return any(fc in ctx for fc in self.financial_context)

    def _is_address_context(
        self, text: str, start: int, end: int, window: int = 150
    ) -> bool:
        """
        Return True if the span is within *window* chars of an address keyword.
        Default window is 150 (wider than original 50) to catch PINs at the end
        of multi-line address blocks.
        """
        ctx = text[max(0, start - window): min(len(text), end + window)].lower()
        return any(ak in ctx for ak in self.address_keywords)

    def _is_embedded_in_alphanumeric(self, text: str, start: int, end: int) -> bool:
        """
        Return True only if the match is directly glued to a letter (no
        space/colon/punctuation between them) — i.e. part of a CIN/PAN token.
        A phone number preceded by 'Telephone: ' should NOT be skipped.
        """
        prev_char = text[start - 1] if start > 0 else ' '
        next_char = text[end] if end < len(text) else ' '
        return prev_char.isalpha() or next_char.isalpha()

    # ------------------------------------------------------------------ #
    #  Sub-detectors                                                       #
    # ------------------------------------------------------------------ #

    def _detect_regex(self, text: str) -> List[PIIEntity]:
        """Run all compiled regex patterns; apply type-specific filters."""
        entities: List[PIIEntity] = []

        # Pre-compute all CIN and PAN span ranges to exclude phone overlaps
        cin_spans = {(m.start(), m.end()) for m in self._cin_re.finditer(text)}
        pan_spans = {(m.start(), m.end()) for m in self._pan_re.finditer(text)}
        structured_spans = cin_spans | pan_spans

        for pii_type, pattern in self.regex_patterns.items():

            # DIN detection is handled separately with context gating
            if pii_type == PIIType.DIN:
                continue

            for match in pattern.finditer(text):
                matched_text = match.group().strip()
                if not matched_text:
                    continue
                start, end = match.start(), match.start() + len(matched_text)
                confidence = 1.0

                # ── PIN_CODE ────────────────────────────────────────────
                if pii_type == PIIType.PIN_CODE:
                    # Skip if purely financial context and no address hint
                    if self._is_financial_context(text, start, end, window=50):
                        if not self._is_address_context(text, start, end, window=150):
                            continue
                    if self._is_address_context(text, start, end, window=150):
                        confidence = 0.9
                    else:
                        continue  # no address context at all — skip

                # ── CREDIT_CARD ─────────────────────────────────────────
                elif pii_type == PIIType.CREDIT_CARD:
                    if self._is_financial_context(text, start, end):
                        continue

                # ── PHONE ───────────────────────────────────────────────
                elif pii_type == PIIType.PHONE:
                    # Skip if directly glued to a letter (embedded in CIN/PAN)
                    if self._is_embedded_in_alphanumeric(text, start, end):
                        continue
                    # Skip if the numeric portion is fully covered by a CIN/PAN
                    digits_only = regex.sub(r'\D', '', matched_text)
                    overlaps_structured = any(
                        text[s:e].find(digits_only[:6]) != -1
                        for s, e in structured_spans
                    )
                    if overlaps_structured:
                        continue
                    # Minimum length guard: at least 8 digits
                    if len(digits_only) < 8:
                        continue

                entities.append(PIIEntity(
                    text=matched_text,
                    pii_type=pii_type,
                    start=start,
                    end=end,
                    confidence=confidence,
                ))
        return entities

    def _detect_ner(self, text: str) -> List[PIIEntity]:
        """
        Run spaCy NER. Map labels to PIIType, apply filters for regulatory
        bodies, legal/financial terms, and single-token all-caps abbreviations.
        """
        doc = self.nlp(text)
        entities: List[PIIEntity] = []

        for ent in doc.ents:
            pii_type = None
            confidence = 1.0

            # ── PERSON ──────────────────────────────────────────────────
            if ent.label_ == "PERSON":
                pii_type = PIIType.PERSON_NAME
                confidence = 0.85
                if len(ent.text.split()) >= 2:
                    confidence = 0.95

            # ── ORG ─────────────────────────────────────────────────────
            elif ent.label_ == "ORG":
                ent_lower = ent.text.lower().strip()

                # Drop very short or stopword-only tokens
                if len(ent.text.strip()) < 3 or ent_lower in self.stopwords:
                    continue

                # Drop regulatory / public bodies
                if any(
                    rb in ent_lower or ent_lower in rb
                    for rb in self.regulatory_bodies
                ):
                    continue

                # Drop known legal/financial boilerplate terms
                if ent_lower in self.legal_financial_terms:
                    continue

                # Drop single-word ALL-CAPS tokens (section headers, acronyms)
                # e.g. "IPO", "AGM", "EGM", "DRHP"
                if (
                    len(ent.text.split()) == 1
                    and ent.text.isupper()
                    and len(ent.text) <= 6
                ):
                    continue

                pii_type = PIIType.COMPANY_NAME
                confidence = 0.8

            # ── GPE / LOC / FAC ─────────────────────────────────────────
            elif ent.label_ in ("GPE", "LOC", "FAC"):
                pii_type = PIIType.ADDRESS
                confidence = 0.7

            # ── DATE ────────────────────────────────────────────────────
            elif ent.label_ == "DATE":
                pii_type = PIIType.DOB
                confidence = 0.5

            if pii_type:
                entities.append(PIIEntity(
                    text=ent.text,
                    pii_type=pii_type,
                    start=ent.start_char,
                    end=ent.end_char,
                    confidence=confidence,
                ))

        return entities

    def _detect_din(self, text: str) -> List[PIIEntity]:
        """
        Context-gated DIN detection.

        Only treat an 8-digit number as a DIN if the surrounding 80 chars
        contain a DIN-related keyword (din, director identification, director id).
        This avoids false positives from the thousands of 8-digit financial
        figures in a prospectus document.
        """
        entities: List[PIIEntity] = []
        din_pattern = self.regex_patterns[PIIType.DIN]

        for match in din_pattern.finditer(text):
            start, end = match.span()
            # Context window: 80 chars before the match
            ctx_start = max(0, start - 80)
            ctx_end = min(len(text), end + 20)
            context = text[ctx_start:ctx_end].lower()

            if any(kw in context for kw in self.din_context_keywords):
                entities.append(PIIEntity(
                    text=match.group(),
                    pii_type=PIIType.DIN,
                    start=start,
                    end=end,
                    confidence=0.95,
                ))

        return entities

    def _detect_addresses(self, text: str) -> List[PIIEntity]:
        """
        Heuristic: expand backward from every PIN code match to build a
        full address entity when address keywords are nearby.
        """
        entities: List[PIIEntity] = []

        for pin_match in self.regex_patterns[PIIType.PIN_CODE].finditer(text):
            pin_start, pin_end = pin_match.start(), pin_match.end()

            # Look back up to 200 characters
            search_start = max(0, pin_start - 200)
            prefix_text = text[search_start:pin_start]

            # Find the earliest address keyword in the prefix window
            earliest_idx = -1
            for keyword in self.address_keywords:
                idx = prefix_text.lower().find(keyword)
                if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                    earliest_idx = idx

            if earliest_idx == -1:
                continue

            addr_start = search_start + earliest_idx
            # Expand backward to the start of the line (up to 300 chars max)
            while addr_start > 0 and text[addr_start - 1] not in ('\n', '\r'):
                if pin_start - addr_start > 300:
                    break
                addr_start -= 1

            addr_text = text[addr_start:pin_end]
            # Strip leading non-alphanumeric chars
            while addr_text and not addr_text[0].isalnum():
                addr_start += 1
                addr_text = text[addr_start:pin_end]

            if addr_text.strip():
                entities.append(PIIEntity(
                    text=addr_text.strip(),
                    pii_type=PIIType.ADDRESS,
                    start=addr_start,
                    end=addr_start + len(addr_text.strip()),
                    confidence=0.85,
                ))

        return entities

    # ------------------------------------------------------------------ #
    #  Overlap resolution                                                  #
    # ------------------------------------------------------------------ #

    def _resolve_overlaps(self, entities: List[PIIEntity]) -> List[PIIEntity]:
        """
        When two entities overlap, keep the longer one; break ties by
        confidence; break further ties by keeping the first (lower start).
        """
        if not entities:
            return []

        # Sort: primary = start ASC, secondary = span length DESC (longer first)
        entities.sort(key=lambda x: (x.start, -(x.end - x.start)))
        resolved: List[PIIEntity] = []

        for current in entities:
            if not resolved:
                resolved.append(current)
                continue

            last = resolved[-1]

            if current.start >= last.end:
                # No overlap
                resolved.append(current)
            else:
                last_len = last.end - last.start
                curr_len = current.end - current.start

                # Current fully inside last → skip current
                if current.start >= last.start and current.end <= last.end:
                    continue
                # Last fully inside current → replace last
                elif last.start >= current.start and last.end <= current.end:
                    resolved.pop()
                    resolved.append(current)
                else:
                    # Partial overlap — prefer higher confidence, then longer
                    if current.confidence > last.confidence:
                        resolved.pop()
                        resolved.append(current)
                    elif current.confidence == last.confidence and curr_len > last_len:
                        resolved.pop()
                        resolved.append(current)
                    # Otherwise keep last (do nothing)

        return resolved

    # ------------------------------------------------------------------ #
    #  Post-processing                                                     #
    # ------------------------------------------------------------------ #

    def _post_process(self, entities: List[PIIEntity], text: str) -> List[PIIEntity]:
        """
        Remove residual false positives:
        - Purely numeric entities in financial contexts
        - DOB entities not near birth-related keywords
        - Single lowercase stopword entities
        """
        final: List[PIIEntity] = []
        for ent in entities:
            clean = regex.sub(r'[\s\-\.,]', '', ent.text)
            is_numeric = clean.isnumeric()

            # Numeric FP in financial context
            if is_numeric and self._is_financial_context(text, ent.start, ent.end):
                continue

            # DOB gate: must be near a birth-related keyword
            if ent.pii_type == PIIType.DOB:
                ctx_start = max(0, ent.start - 100)
                ctx_end = min(len(text), ent.end + 100)
                ctx = text[ctx_start:ctx_end].lower()
                if not any(dk in ctx for dk in self.dob_keywords):
                    continue

            # Drop single-token all-lowercase stopwords
            if (
                len(ent.text.split()) == 1
                and ent.text.islower()
                and ent.text in self.stopwords
            ):
                continue

            final.append(ent)

        return final
