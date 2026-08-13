from enum import Enum, auto
from dataclasses import dataclass

class PIIType(Enum):
    PERSON_NAME = auto()
    EMAIL = auto()
    PHONE = auto()
    COMPANY_NAME = auto()
    ADDRESS = auto()
    SSN = auto()
    CREDIT_CARD = auto()
    DOB = auto()
    IP_ADDRESS = auto()
    CIN = auto()
    DIN = auto()
    PAN = auto()
    URL = auto()
    PIN_CODE = auto()

@dataclass
class PIIEntity:
    text: str
    pii_type: PIIType
    start: int
    end: int
    confidence: float = 1.0

    def __repr__(self) -> str:
        return f"[{self.pii_type.name}: {self.text}]"
