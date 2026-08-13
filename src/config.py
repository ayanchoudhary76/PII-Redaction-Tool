import regex
from .entity_types import PIIType

# ---------------------------------------------------------------------------
# PHONE patterns — ordered from most-specific to least-specific so the
# alternation matches the longest format first.
#
# Covers:
#   +91 20 45053237  |  + 91 20 45053237  (Indian landline, international)
#   +91 98765 43210  |  91-98765-43210    (Indian mobile, international)
#   020 45053237     |  020-45053237      (STD-code landlines)
#   98765 43210      |  9876543210        (bare 10-digit mobile)
# ---------------------------------------------------------------------------
_PHONE_RE = regex.compile(
    r'(?:'
    # --- Group A: explicit +91 / + 91 country code ---
    r'\+\s?91[\s\-]?(?:\(?\d{2,5}\)?[\s\-])?\d{4,5}[\s\-]?\d{4,5}'
    r'|'
    # --- Group B: 91 without + (e.g. 91-20-45053237) ---
    r'91[\s\-]\(?\d{2,5}\)?[\s\-]\d{4,5}[\s\-]?\d{4,5}'
    r'|'
    # --- Group C: STD code (2–5 digits) followed by subscriber (7–8 digits) ---
    r'\(?\d{2,5}\)?[\s\-]\d{4,5}[\s\-]?\d{3,4}'
    r'|'
    # --- Group D: plain 10-digit mobile (starts 6-9) ---
    r'[6-9]\d{4}[\s\-]?\d{5}'
    r')'
)

REGEX_PATTERNS = {
    PIIType.EMAIL: regex.compile(r'[\w\.\-\+]+@[\w\.\-]+\.\w{2,}'),
    PIIType.PHONE: _PHONE_RE,
    PIIType.SSN: regex.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    PIIType.CREDIT_CARD: regex.compile(r'\b(?:\d{4}[\s\-]?){3}\d{4}\b'),
    PIIType.IP_ADDRESS: regex.compile(r'\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b'),
    PIIType.CIN: regex.compile(r'[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{5,6}'),
    PIIType.PAN: regex.compile(r'[A-Z]{3}[PCHABGJLFT][A-Z]\d{4}[A-Z]'),
    PIIType.URL: regex.compile(r'(?:https?://|www\.)\S+'),
    PIIType.PIN_CODE: regex.compile(r'\b[1-9]\d{2}\s?\d{3}\b'),
    # DIN: bare 8-digit number — used only in context-gated detection below
    PIIType.DIN: regex.compile(r'\b\d{8}\b'),
}

REGULATORY_BODIES = [
    'SEBI', 'RBI', 'NSE', 'BSE', 'MCA', 'ROC', 'NSDL', 'CDSL',
    'Ministry of Corporate Affairs', 'Reserve Bank of India',
    'Securities and Exchange Board of India', 'National Stock Exchange',
    'Bombay Stock Exchange', 'Government of India', 'Income Tax',
    'FEMA', 'Companies Act',
]

FINANCIAL_NUMBER_CONTEXT = [
    '\u20b9', 'Rs', 'INR', 'million', 'crore', 'lakh', 'shares',
    'equity', 'face value', 'aggregating',
]

# Keywords indicating a nearby 8-digit number is a DIN
DIN_CONTEXT_KEYWORDS = ['din', 'director identification', 'director id']

# Extended address keywords (used for PIN code context gating)
ADDRESS_KEYWORDS = [
    # Cities
    'pune', 'mumbai', 'delhi', 'bangalore', 'bengaluru', 'chennai',
    'kolkata', 'hyderabad', 'ahmedabad', 'jaipur', 'surat', 'lucknow',
    'maharashtra', 'india',
    # Address structure words
    'village', 'taluka', 'district', 'road', 'street', 'floor', 'tower',
    'nagar', 'marg', 'colony', 'ward', 'lane', 'plot', 'survey',
    # Common address labels in Indian docs
    'office', 'registered', 'address', 'pincode', 'pin code', 'zip',
    'postal', 'city', 'state', 'locality', 'sector', 'block',
]

# Legal/financial terms that spaCy often misclassifies as ORG
LEGAL_FINANCIAL_TERMS = {
    'offer', 'fresh issue', 'equity', 'equity shares', 'book building',
    'ipo', 'agm', 'egm', 'board', 'audit committee', 'shareholders',
    'registrar', 'debenture', 'prospectus', 'schedule', 'section',
    'chapter', 'clause', 'article', 'regulation', 'act', 'rule',
    'committee', 'allotment', 'listing', 'issue', 'shares', 'units',
    'fund', 'net', 'promoter', 'subsidiary', 'associate', 'group',
    'exchange', 'market', 'stock', 'capital', 'debt', 'revenue',
    'income', 'profit', 'loss', 'assets', 'liabilities', 'balance',
    'statement', 'report', 'annexure', 'appendix', 'exhibit',
    'amendment', 'notification', 'circular', 'order', 'direction',
}
