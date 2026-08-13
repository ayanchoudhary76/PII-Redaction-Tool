import warnings
import regex
import spacy
from typing import List

from .entity_types import PIIType, PIIEntity
from .config import REGEX_PATTERNS, REGULATORY_BODIES, FINANCIAL_NUMBER_CONTEXT

class PIIDetector:
    """
    Hybrid PII detection engine combining regex and NLP (spaCy).
    """

    def __init__(self):
        # Load spaCy model
        try:
            self.nlp = spacy.load('en_core_web_lg')
        except OSError:
            try:
                self.nlp = spacy.load('en_core_web_sm')
                warnings.warn("en_core_web_lg not found. Loaded en_core_web_sm as fallback.")
            except OSError:
                raise RuntimeError("No spaCy model found. Please run `python -m spacy download en_core_web_sm` or `en_core_web_lg`")
        
        self.regex_patterns = REGEX_PATTERNS
        self.regulatory_bodies = [rb.lower() for rb in REGULATORY_BODIES]
        self.financial_context = [fc.lower() for fc in FINANCIAL_NUMBER_CONTEXT]
        
        # Stopwords for simple string matching removal
        self.stopwords = set(spacy.lang.en.stop_words.STOP_WORDS)
        
        self.address_keywords = [
            'pune', 'mumbai', 'maharashtra', 'india', 'village', 'taluka', 
            'district', 'road', 'street', 'floor', 'tower', 'nagar', 'marg',
            'colony', 'ward', 'survey no', 'plot no', 'lane'
        ]
        
        self.dob_keywords = ['born', 'birth', 'dob', 'age', 'date of birth']

    def detect(self, text: str) -> List[PIIEntity]:
        """
        Main method: Runs all detectors, merges, and resolves overlaps.
        Returns a deduplicated, sorted list of PIIEntity objects.
        """
        if not text or not text.strip():
            return []

        entities: List[PIIEntity] = []
        
        # 1. Regex-based detection
        entities.extend(self._detect_regex(text))
        
        # 2. NER-based detection
        entities.extend(self._detect_ner(text))
        
        # 3. Address detection heuristics
        entities.extend(self._detect_addresses(text))
        
        # 4. Resolve overlaps
        entities = self._resolve_overlaps(entities)
        
        # 5. Post-processing
        entities = self._post_process(entities, text)
        
        # Sort finally by start position
        entities.sort(key=lambda e: e.start)
        
        return entities

    def _is_financial_context(self, text: str, start: int, end: int, window: int = 50) -> bool:
        """Check if surrounded by financial keywords"""
        ctx_start = max(0, start - window)
        ctx_end = min(len(text), end + window)
        context = text[ctx_start:ctx_end].lower()
        return any(fc in context for fc in self.financial_context)

    def _is_address_context(self, text: str, start: int, end: int, window: int = 50) -> bool:
        """Check if surrounded by address keywords"""
        ctx_start = max(0, start - window)
        ctx_end = min(len(text), end + window)
        context = text[ctx_start:ctx_end].lower()
        return any(ak in context for ak in self.address_keywords)

    def _detect_regex(self, text: str) -> List[PIIEntity]:
        entities = []
        for pii_type, pattern in self.regex_patterns.items():
            for match in pattern.finditer(text):
                matched_text = match.group()
                start, end = match.span()
                confidence = 1.0

                if pii_type == PIIType.PIN_CODE:
                    # Only match if near address-related words, and NOT near financial words
                    if self._is_financial_context(text, start, end) and not self._is_address_context(text, start, end):
                        continue
                    if self._is_address_context(text, start, end):
                        confidence = 0.9
                    else:
                        continue # Skip if it doesn't look like an address at all
                        
                if pii_type == PIIType.CREDIT_CARD:
                    if self._is_financial_context(text, start, end):
                        continue
                        
                if pii_type == PIIType.PHONE:
                    # Skip numbers embedded in CIN/PAN which are alphanumeric
                    prev_char = text[start-1] if start > 0 else ' '
                    next_char = text[end] if end < len(text) else ' '
                    if prev_char.isalpha() or next_char.isalpha():
                        continue

                entities.append(PIIEntity(
                    text=matched_text,
                    pii_type=pii_type,
                    start=start,
                    end=end,
                    confidence=confidence
                ))
        return entities

    def _detect_ner(self, text: str) -> List[PIIEntity]:
        doc = self.nlp(text)
        entities = []
        
        for ent in doc.ents:
            pii_type = None
            confidence = 1.0
            
            if ent.label_ == "PERSON":
                pii_type = PIIType.PERSON_NAME
                confidence = 0.85
                if len(ent.text.split()) >= 2:
                    confidence = 0.95
                    
            elif ent.label_ == "ORG":
                # Filter out short or common words
                if len(ent.text) < 3 or ent.text.lower() in self.stopwords:
                    continue
                # Filter out regulatory bodies
                is_regulatory = False
                ent_lower = ent.text.lower()
                for rb in self.regulatory_bodies:
                    if rb in ent_lower or ent_lower in rb:
                        is_regulatory = True
                        break
                if is_regulatory:
                    continue
                    
                pii_type = PIIType.COMPANY_NAME
                confidence = 0.8
                
            elif ent.label_ in ["GPE", "LOC", "FAC"]:
                pii_type = PIIType.ADDRESS
                confidence = 0.7
                
            elif ent.label_ == "DATE":
                pii_type = PIIType.DOB
                confidence = 0.5
                
            if pii_type:
                entities.append(PIIEntity(
                    text=ent.text,
                    pii_type=pii_type,
                    start=ent.start_char,
                    end=ent.end_char,
                    confidence=confidence
                ))
                
        return entities

    def _detect_addresses(self, text: str) -> List[PIIEntity]:
        """
        Combine nearby GPE/LOC/Address keywords with PIN codes to form full address entities.
        """
        entities = []
        
        for pin_match in self.regex_patterns[PIIType.PIN_CODE].finditer(text):
            pin_end = pin_match.end()
            pin_start = pin_match.start()
            
            # Look back up to 150 characters
            search_start = max(0, pin_start - 150)
            prefix_text = text[search_start:pin_start]
            
            # Check if any address keyword is in the prefix
            earliest_match_idx = -1
            for keyword in self.address_keywords:
                idx = prefix_text.lower().find(keyword)
                if idx != -1:
                    # Find the earliest keyword in this window
                    if earliest_match_idx == -1 or idx < earliest_match_idx:
                        earliest_match_idx = idx
            
            if earliest_match_idx != -1:
                addr_start = search_start + earliest_match_idx
                # Attempt to expand backward to previous newline if close
                while addr_start > 0 and text[addr_start-1] not in ['\n', '\r']:
                    if pin_start - addr_start > 250:
                        break
                    addr_start -= 1
                    
                addr_text = text[addr_start:pin_end]
                # Clean up leading whitespace/punctuation
                while addr_text and not addr_text[0].isalnum():
                    addr_start += 1
                    addr_text = text[addr_start:pin_end]
                    
                if addr_text.strip():
                    entities.append(PIIEntity(
                        text=addr_text.strip(),
                        pii_type=PIIType.ADDRESS,
                        start=addr_start,
                        end=addr_start + len(addr_text.strip()),
                        confidence=0.85
                    ))
                
        return entities

    def _resolve_overlaps(self, entities: List[PIIEntity]) -> List[PIIEntity]:
        if not entities:
            return []
            
        # Sort primarily by start, secondarily by longest match (descending end position)
        entities.sort(key=lambda x: (x.start, -x.end))
        resolved = []
        
        for current in entities:
            if not resolved:
                resolved.append(current)
                continue
                
            last = resolved[-1]
            
            # No overlap
            if current.start >= last.end:
                resolved.append(current)
            else:
                last_len = last.end - last.start
                curr_len = current.end - current.start
                
                # If one completely contains the other, keep the longer one
                if current.start >= last.start and current.end <= last.end:
                    continue # current is completely contained in last
                elif last.start >= current.start and last.end <= current.end:
                    resolved.pop()
                    resolved.append(current)
                else:
                    # Partial overlap
                    if current.confidence > last.confidence:
                        resolved.pop()
                        resolved.append(current)
                    elif current.confidence < last.confidence:
                        continue 
                    else:
                        # same confidence, keep longer
                        if curr_len > last_len:
                            resolved.pop()
                            resolved.append(current)
                        # if same length and same confidence, arbitrarily keep last (so do nothing)
                        
        return resolved

    def _post_process(self, entities: List[PIIEntity], text: str) -> List[PIIEntity]:
        final_entities = []
        for ent in entities:
            clean_text = regex.sub(r'[\s\-\.,]', '', ent.text)
            is_numeric = clean_text.isnumeric()
            
            # Remove purely numeric matches in financial contexts
            if is_numeric and self._is_financial_context(text, ent.start, ent.end):
                continue
                
            # Remove DOB if not near birth keywords
            if ent.pii_type == PIIType.DOB:
                ctx_start = max(0, ent.start - 100)
                ctx_end = min(len(text), ent.end + 100)
                context = text[ctx_start:ctx_end].lower()
                if not any(dk in context for dk in self.dob_keywords):
                    continue
                    
            # Remove generic lowercase stop words
            if len(ent.text.split()) == 1 and ent.text.islower() and ent.text in self.stopwords:
                continue
                
            final_entities.append(ent)
            
        return final_entities
