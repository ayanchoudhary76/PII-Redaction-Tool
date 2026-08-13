import regex
from .entity_types import PIIType

REGEX_PATTERNS = {
    PIIType.EMAIL: regex.compile(r'[\w\.\-\+]+@[\w\.\-]+\.\w{2,}'),
    PIIType.PHONE: regex.compile(r'\+?(?:91[\-\s]?)?[6-9]\d{9}|\b\d{3}[-\.\s]??\d{3}[-\.\s]??\d{4}\b'),
    PIIType.SSN: regex.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    PIIType.CREDIT_CARD: regex.compile(r'\b(?:\d{4}[\s\-]?){3}\d{4}\b'),
    PIIType.IP_ADDRESS: regex.compile(r'\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b'),
    PIIType.CIN: regex.compile(r'[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{5,6}'),
    PIIType.PAN: regex.compile(r'[A-Z]{3}[PCHABGJLFT][A-Z]\d{4}[A-Z]'),
    PIIType.URL: regex.compile(r'(?:https?://|www\.)\S+'),
    PIIType.PIN_CODE: regex.compile(r'\b[1-9]\d{2}\s?\d{3}\b'),
}

REGULATORY_BODIES = [
    'SEBI', 'RBI', 'NSE', 'BSE', 'MCA', 'ROC', 'NSDL', 'CDSL', 
    'Ministry of Corporate Affairs', 'Reserve Bank of India', 
    'Securities and Exchange Board of India', 'National Stock Exchange', 
    'Bombay Stock Exchange', 'Government of India', 'Income Tax', 
    'FEMA', 'Companies Act'
]

FINANCIAL_NUMBER_CONTEXT = [
    '₹', 'Rs', 'INR', 'million', 'crore', 'lakh', 'shares', 
    'equity', 'face value', 'aggregating'
]
