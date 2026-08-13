"""
pii_replacer.py
---------------
Generates consistent, realistic fake replacements for detected PII entities.

The CORE invariant: the same real PII value always maps to the same fake value
throughout an entire document, even across multiple calls to `replace()`.
"""

import random
import regex
from datetime import datetime
from faker import Faker
from typing import Optional

from .entity_types import PIIType, PIIEntity


# Indian state codes for CIN generation
_INDIAN_STATE_CODES = [
    "AN", "AP", "AR", "AS", "BR", "CH", "CG", "DH", "DD", "DL",
    "GA", "GJ", "HR", "HP", "JK", "JH", "KA", "KL", "LA", "LD",
    "MP", "MH", "MN", "ML", "MZ", "NL", "OD", "PY", "PB", "RJ",
    "SK", "TN", "TS", "TR", "UP", "UK", "WB",
]

# Valid PAN 4th-character values (type codes)
_PAN_TYPE_CHARS = list("PCHABGJLFT")

# Common Indian company suffixes to preserve
_COMPANY_SUFFIXES = [
    "Private Limited", "Pvt. Ltd.", "Pvt Ltd", "Limited", "Ltd.",
    "Ltd", "LLP", "& Co.", "& Associates", "Inc.", "Inc",
]

# Date format patterns for round-trip parsing/formatting
_DATE_FORMATS = [
    ("%d/%m/%Y", r"\d{2}/\d{2}/\d{4}"),
    ("%d-%m-%Y", r"\d{2}-\d{2}-\d{4}"),
    ("%Y-%m-%d", r"\d{4}-\d{2}-\d{2}"),
    ("%B %d, %Y", r"[A-Za-z]+ \d{1,2}, \d{4}"),
    ("%d %B %Y", r"\d{1,2} [A-Za-z]+ \d{4}"),
    ("%d.%m.%Y", r"\d{2}\.\d{2}\.\d{4}"),
]


class PIIReplacer:
    """
    Generates and caches consistent fake replacements for PII entities.

    Usage
    -----
    replacer = PIIReplacer(seed=42)
    fake_value = replacer.replace(entity)   # idempotent for the same entity.text
    print(replacer.get_mapping_report())
    """

    def __init__(self, seed: int = 42) -> None:
        # Primary locale: Indian English; secondary: US English for variety
        self.faker_in = Faker(["en_IN", "en_US"])
        self.faker_us = Faker("en_US")
        Faker.seed(seed)
        random.seed(seed)

        # real_text (lowercased) → fake_value
        self.mapping: dict[str, str] = {}

        # person_name_lower → fake_name  (for coherent email derivation)
        self.name_email_links: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def replace(self, entity: PIIEntity) -> str:
        """
        Return a fake replacement for *entity*, using a cached value if the
        same real text has been seen before (case-insensitive key).

        The output case is adjusted to match the original text:
        - ALL CAPS  → fake in ALL CAPS
        - Title Case → fake in Title Case
        - lower      → fake in lower
        """
        key = entity.text.lower().strip()

        if key not in self.mapping:
            fake = self._generate(entity)
            self.mapping[key] = fake

        fake = self.mapping[key]
        return self._match_case(entity.text, fake)

    def get_mapping_report(self) -> str:
        """Return a human-readable report of all real -> fake mappings."""
        from datetime import datetime as _dt
        if not self.mapping:
            return "No PII entities have been replaced yet."

        run_ts = _dt.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [
            "=" * 60,
            "PII Replacement Mapping Report",
            f"Generated : {run_ts}",
            "=" * 60,
            "",
        ]
        for real, fake in sorted(self.mapping.items()):
            lines.append(f"  {real!r:45s} -> {fake!r}")
        lines.append("")
        lines.append(f"Total mappings: {len(self.mapping)}")
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    #  Internal dispatcher                                                 #
    # ------------------------------------------------------------------ #

    def _generate(self, entity: PIIEntity) -> str:
        """Dispatch to the correct type-specific generator."""
        dispatch = {
            PIIType.PERSON_NAME:  self._fake_person_name,
            PIIType.EMAIL:        self._fake_email,
            PIIType.PHONE:        self._fake_phone,
            PIIType.COMPANY_NAME: self._fake_company,
            PIIType.ADDRESS:      self._fake_address,
            PIIType.SSN:          self._fake_ssn,
            PIIType.CREDIT_CARD:  self._fake_credit_card,
            PIIType.DOB:          self._fake_dob,
            PIIType.IP_ADDRESS:   self._fake_ip,
            PIIType.CIN:          self._fake_cin,
            PIIType.DIN:          self._fake_din,
            PIIType.PAN:          self._fake_pan,
            PIIType.URL:          self._fake_url,
            PIIType.PIN_CODE:     self._fake_pin_code,
        }
        generator = dispatch.get(entity.pii_type)
        if generator is None:
            return entity.text  # unknown type — return as-is
        return generator(entity.text)

    # ------------------------------------------------------------------ #
    #  Type-specific generators                                            #
    # ------------------------------------------------------------------ #

    def _fake_person_name(self, real_name: str) -> str:
        """Generate a fake full name with matching number of parts."""
        parts = real_name.split()
        n_parts = len(parts)
        if n_parts >= 3:
            fake = (
                f"{self.faker_in.first_name()} "
                f"{self.faker_in.first_name()} "
                f"{self.faker_in.last_name()}"
            )
        elif n_parts == 2:
            fake = f"{self.faker_in.first_name()} {self.faker_in.last_name()}"
        else:
            fake = self.faker_in.first_name()

        self.name_email_links[real_name.lower()] = fake
        return fake

    def _fake_email(self, real_email: str) -> str:
        """
        Derive email from a linked fake person name when possible;
        otherwise fall back to Faker.  Always use a safe placeholder domain.
        """
        safe_domains = ["example.com", "example.org", "test.com", "sample.net"]
        domain = random.choice(safe_domains)

        local = real_email.split("@")[0].lower()
        # Check for any known person name whose parts appear in the local part
        matched_fake_name: Optional[str] = None
        for real_name_lower, fake_name in self.name_email_links.items():
            name_parts = real_name_lower.replace(" ", ".")
            # Fuzzy: check if most parts of the name appear in the local part
            parts_found = sum(
                1 for p in real_name_lower.split() if p in local
            )
            if parts_found >= 1 and len(real_name_lower.split()) > 0:
                matched_fake_name = fake_name
                break

        if matched_fake_name:
            fake_local = matched_fake_name.lower().replace(" ", ".")
        else:
            fake_local = self.faker_us.user_name()

        return f"{fake_local}@{domain}"

    def _fake_phone(self, real_phone: str) -> str:
        """Preserve phone format (Indian mobile, +91, landline with STD code)."""
        stripped = regex.sub(r"[\s\-\(\)]", "", real_phone)

        # +91 international format
        if real_phone.startswith("+91"):
            digits = "".join(random.choices("6789", k=1)) + "".join(
                random.choices("0123456789", k=9)
            )
            return f"+91 {digits[:5]} {digits[5:]}"

        # 10-digit mobile (may start with 91)
        if len(stripped) == 12 and stripped.startswith("91"):
            digits = "".join(random.choices("6789", k=1)) + "".join(
                random.choices("0123456789", k=9)
            )
            return f"91{digits}"

        if len(stripped) == 10 and stripped[0] in "6789":
            digits = "".join(random.choices("6789", k=1)) + "".join(
                random.choices("0123456789", k=9)
            )
            # Preserve separator style of original
            sep = " " if " " in real_phone else ("-" if "-" in real_phone else "")
            if sep:
                return f"{digits[:5]}{sep}{digits[5:]}"
            return digits

        # Landline with STD code: e.g. "020 45053237" or "011-27654321"
        parts = regex.split(r"[\s\-]", real_phone.strip())
        if len(parts) == 2:
            std = "".join(random.choices("0123456789", k=len(parts[0])))
            local = "".join(random.choices("0123456789", k=len(parts[1])))
            sep = " " if " " in real_phone else "-"
            return f"{std}{sep}{local}"

        # Fallback
        return self.faker_in.phone_number()

    def _fake_company(self, real_company: str) -> str:
        """Preserve the legal suffix (Limited, LLP, etc.) if present."""
        suffix_found: Optional[str] = None
        for suffix in _COMPANY_SUFFIXES:
            if real_company.strip().endswith(suffix):
                suffix_found = suffix
                break

        fake_base = self.faker_us.company()
        # Strip any suffix faker appended
        for suffix in _COMPANY_SUFFIXES:
            if fake_base.endswith(suffix):
                fake_base = fake_base[: -len(suffix)].strip().rstrip(",")
                break

        if suffix_found:
            return f"{fake_base} {suffix_found}"
        return fake_base

    def _fake_address(self, real_address: str) -> str:
        """Generate an Indian-style fake address with similar line structure."""
        n_lines = real_address.count("\n") + 1
        street = self.faker_in.street_address()
        city = self.faker_in.city()
        state = self.faker_in.state()
        pin = self._random_indian_pin()

        if n_lines == 1:
            return f"{street}, {city}, {state} - {pin}"
        elif n_lines == 2:
            return f"{street},\n{city}, {state} - {pin}"
        else:
            district = self.faker_in.city()
            return f"{street},\n{district},\n{city}, {state} - {pin}"

    def _fake_ssn(self, real_ssn: str) -> str:
        """Generate a fake US-style SSN."""
        return self.faker_us.ssn()

    def _fake_credit_card(self, real_cc: str) -> str:
        """Generate a fake credit card number matching the original separator style."""
        fake_number = self.faker_us.credit_card_number(card_type=None)
        # Detect separator in original
        if "-" in real_cc:
            return "-".join(
                fake_number[i : i + 4] for i in range(0, len(fake_number), 4)
            )
        elif " " in real_cc:
            return " ".join(
                fake_number[i : i + 4] for i in range(0, len(fake_number), 4)
            )
        return fake_number

    def _fake_dob(self, real_dob: str) -> str:
        """Generate a fake date of birth matching the original date format."""
        fake_date = self.faker_us.date_of_birth(minimum_age=25, maximum_age=70)

        for fmt, pattern in _DATE_FORMATS:
            if regex.fullmatch(pattern, real_dob.strip()):
                return fake_date.strftime(fmt)

        # Fallback: try to parse then reformat
        for fmt, _ in _DATE_FORMATS:
            try:
                datetime.strptime(real_dob.strip(), fmt)
                return fake_date.strftime(fmt)
            except ValueError:
                continue

        return fake_date.strftime("%d/%m/%Y")

    def _fake_ip(self, real_ip: str) -> str:
        """Generate a fake IPv4 address."""
        return self.faker_us.ipv4()

    def _fake_cin(self, real_cin: str) -> str:
        """
        Generate a structurally valid fake CIN.
        Format: [U/L][5 digits][2-letter state][4-digit year][3-letter type][5-6 digits]
        """
        prefix = random.choice("UL")
        digits1 = "".join(random.choices("0123456789", k=5))
        state = random.choice(_INDIAN_STATE_CODES)
        year = str(random.randint(1956, 2023))
        entity_type = "".join(random.choices("ABCDEFGHJKLMNPRSTUVWXYZ", k=3))
        # Match trailing digit length of original
        trailing_len = len(regex.findall(r"\d+$", real_cin)[0]) if regex.search(r"\d+$", real_cin) else 6
        trailing = "".join(random.choices("0123456789", k=trailing_len))
        return f"{prefix}{digits1}{state}{year}{entity_type}{trailing}"

    def _fake_din(self, real_din: str) -> str:
        """Generate a fake 8-digit Director Identification Number."""
        return "".join(random.choices("0123456789", k=8))

    def _fake_pan(self, real_pan: str) -> str:
        """
        Generate a structurally valid fake PAN.
        Format: [3 uppercase][type from PCHABGJLFT][uppercase][4 digits][uppercase]
        """
        part1 = "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=3))
        type_char = random.choice(_PAN_TYPE_CHARS)
        part2 = random.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        digits = "".join(random.choices("0123456789", k=4))
        check = random.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        return f"{part1}{type_char}{part2}{digits}{check}"

    def _fake_url(self, real_url: str) -> str:
        """Generate a fake URL preserving the scheme (http/https/www)."""
        fake_domain = self.faker_us.domain_name()
        if real_url.startswith("https://"):
            return f"https://{fake_domain}"
        elif real_url.startswith("http://"):
            return f"http://{fake_domain}"
        elif real_url.startswith("www."):
            return f"www.{fake_domain}"
        return self.faker_us.url()

    def _fake_pin_code(self, real_pin: str) -> str:
        """Generate a random valid-looking Indian 6-digit PIN, preserving spacing."""
        pin = self._random_indian_pin()
        # Preserve inner space if original had one: "410 501"
        if " " in real_pin.strip():
            return f"{pin[:3]} {pin[3:]}"
        return pin

    # ------------------------------------------------------------------ #
    #  Utilities                                                           #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _random_indian_pin() -> str:
        """Return a random 6-digit Indian PIN code (first digit 1-9)."""
        first = random.choice("123456789")
        rest = "".join(random.choices("0123456789", k=5))
        return f"{first}{rest}"

    @staticmethod
    def _match_case(original: str, fake: str) -> str:
        """
        Adjust *fake* to mirror the case style of *original*.
        - ALL CAPS  → ALL CAPS fake
        - Title Case → Title Case fake
        - lower     → lower fake
        - Mixed     → return fake as generated
        """
        if original.isupper():
            return fake.upper()
        if original.istitle():
            return fake.title()
        if original.islower():
            return fake.lower()
        return fake
