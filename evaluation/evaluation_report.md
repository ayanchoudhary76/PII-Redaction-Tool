# PII Redaction Evaluation Report

> **Generated:** 2026-08-13 19:24  
> **Original document:** `Red Herring Prospectus.docx`  
> **Redacted document:** `Red Herring Prospectus_redacted.docx`  

---

## 1. Executive Summary

### Text-Match Recall (Primary Metric)

> This metric directly checks whether each original PII string still appears
> verbatim in the redacted document. It is **not** affected by the detector
> firing on realistic fake replacements.

| Metric | Value |
|--------|-------|
| Unique PII values in original | **854** |
| Successfully redacted (not found in output) | **656** |
| Leaked PII (still found verbatim in output) | **198** |
| **Text-Match Recall** | **76.8%** (Needs improvement) |
| Unique real→fake mappings | **812** |
| Consistency issues | **12** |

### Per-Type Text-Match Recall

| PII Type | Unique Values | Redacted | Leaked | Recall |
|----------|:-------------:|:--------:|:------:|:------:|
| `ADDRESS` | 98 | 77 | 21 | 78.6% ❌ |
| `CIN` | 4 | 4 | 0 | 100.0% ✅ |
| `COMPANY_NAME` | 501 | 381 | 120 | 76.0% ❌ |
| `DOB` | 29 | 6 | 23 | 20.7% ❌ |
| `EMAIL` | 26 | 26 | 0 | 100.0% ✅ |
| `PERSON_NAME` | 136 | 103 | 33 | 75.7% ❌ |
| `PHONE` | 22 | 22 | 0 | 100.0% ✅ |
| `PIN_CODE` | 1 | 0 | 1 | 0.0% ❌ |
| `URL` | 37 | 37 | 0 | 100.0% ✅ |

### Targeted Checks (High-Value PII Types)

| Check | Unique in Original | Leaked | Recall | Status |
|-------|:-----------------:|:------:|:------:|:------:|
| Original Emails in redacted doc | 26 | 0 | 100.0% | ✅ |
| Original Phone numbers in redacted doc | 22 | 0 | 100.0% | ✅ |
| Original Person names in redacted doc | 136 | 33 | 75.7% | ❌ |
| *(leaked examples: `QIB Bidders`, `UPI Bidders`, `Email`)* | | | | |
| Original CIN numbers in redacted doc | 4 | 0 | 100.0% | ✅ |
| Original URLs in redacted doc | 37 | 0 | 100.0% | ✅ |

### Leaked PII Samples (up to 20)

The following original PII strings were found verbatim in the redacted document:

- `COMPANY_NAME: 'Maharashtra'`
- `ADDRESS: 'India'`
- `PERSON_NAME: 'KUSHAL SUBBAYYA HEGDE'`
- `PERSON_NAME: 'PUSHPA KUSHAL HEGDE'`
- `PERSON_NAME: 'KUSHAL HEGDE'`
- `PERSON_NAME: 'Offer'`
- `COMPANY_NAME: 'OFFER FOR'`
- `PERSON_NAME: 'Kushal Subbayya Hegde'`
- `COMPANY_NAME: 'Statutory Auditors'`
- `DOB: 'December 10, 2025'`
- `PERSON_NAME: 'Promoters'`
- `COMPANY_NAME: 'Split of Equity Shares'`
- `COMPANY_NAME: 'the Equity Shares'`
- `PERSON_NAME: 'Cap Price'`
- `COMPANY_NAME: 'Offer Price'`
- `PERSON_NAME: 'RISKS'`
- `COMPANY_NAME: 'Bidders'`
- `COMPANY_NAME: 'the Securities and Exchange Board'`
- `COMPANY_NAME: 'inter alia'`
- `COMPANY_NAME: 'Promoter Selling'`

---

## 2. Residual Entity Detection (Secondary Metric)

> **Note:** This metric re-runs the PII detector on the redacted document.
> Because we replace real PII with realistic-looking fake alternatives
> (e.g., real company names → fake company names), the detector naturally
> fires on these fakes, inflating the "residual" count. The Text-Match
> evaluation in Section 1 is the more accurate measure of redaction quality.

| Metric | Value |
|--------|-------|
| Detector hits in original | 3299 |
| Detector hits in redacted | 5433 |
| Raw residual rate | 164.7% |
| Naive recall estimate | -64.7% *(inflated by fake-PII hits)* |

### Per-Type Detector Counts

| PII Type | Original Hits | Redacted Hits | Raw Rate |
|----------|:-------------:|:-------------:|:--------:|
| `ADDRESS` | 385 | 1866 | -384.7% |
| `CIN` | 9 | 9 | 0.0% |
| `COMPANY_NAME` | 1944 | 1310 | 32.6% |
| `DOB` | 55 | 26 | 52.7% |
| `EMAIL` | 69 | 66 | 4.3% |
| `PERSON_NAME` | 728 | 2049 | -181.5% |
| `PHONE` | 49 | 41 | 16.3% |
| `PIN_CODE` | 1 | 7 | -600.0% |
| `URL` | 59 | 59 | 0.0% |

> **Expected zero-count types** (not typical in Indian financial docs): `CREDIT_CARD`, `IP_ADDRESS`, `SSN`
> **Unexpected zero-count types** (may indicate detector gaps): `DIN`, `PAN`

---

## 3. Consistency Report

- **Total unique real PII values mapped:** 812
- **Consistency issues:** 12

> [!WARNING]
> The following inconsistencies were detected:
>
> - Fake value 'Xavier' is shared by 2 real values: '7,559.52', 'baner'
> - Fake value 'michael.dubey@sample.net' is shared by 2 real values: 'anand.soni@bajajfinserv.in', 'hitesh.ramani@citi.com'
> - Fake value 'michael.dubey@example.com' is shared by 3 real values: 'ashishmp@federalbank.co.in', 'cherag.gyara@icicibank.com', 'parag.pansare@kirtanepandit.com'
> - Fake value 'Davis and Sons' is shared by 2 real values: 'corporate social responsibility committee', 'one world centre'
> - Fake value 'Buchanan and Sons' is shared by 2 real values: 'designated cdp locations', 'scsb branches'
> - Fake value 'kelly.bhavya.warner@sample.net' is shared by 2 real values: 'eric.bacha@hdfcbank.com', 'rm6.ifbpune@sbi.co.in'
> - Fake value 'Clark' is shared by 2 real values: 'green shoe option', 'key management personnel'
> - Fake value 'michael.dubey@test.com' is shared by 2 real values: 'hingnetare@gmail.com', 'sachin.gawade@hdfcbank.com'
> - Fake value 'Green LLC' is shared by 2 real values: 'inter-state transmission system', 'post-offer equity share'
> - Fake value 'Johnson LLC' is shared by 3 real values: 'securities transaction tax', 'the phase ii expansion', 'trade'
> - Fake value 'michelle.kevin.chaudhary@test.com' is shared by 2 real values: 'siddharth.jadhav@hdfcbank.com', 'tushar.gavankar@hdfcbank.com'
> - Fake value 'Davis LLC' is shared by 2 real values: 'specialized', 'working days'

---

## 4. Manual Precision Sample

A random sample of **50** detected entities is listed below.  
Mark each row as **TP** (true positive) or **FP** (false positive) to estimate precision.

| # | Detected Text | Type | Conf. | Context (±80 chars) |
|---|--------------|------|-------|---------------------|
| 1 | `Fraud` | `COMPANY_NAME` | 0.80 | Fraudulent Borrower |
| 2 | `MAKALU FAMILY TRUST` | `COMPANY_NAME` | 0.80 | …SHAL HEGDE, RAKHI GIRIJA SHETTY, DHAULAGIRI FAMILY TRUST, EVEREST FAMILY TRUST, MAKALU FAMILY TRUST, BROAD FAMILY TR… |
| 3 | `OFFER FOR` | `COMPANY_NAME` | 0.80 | SIZE	OF	THE OFFER FOR SALE |
| 4 | `India` | `ADDRESS` | 0.70 | Maharashtra, India |
| 5 | `RoC` | `ADDRESS` | 0.70 | …tered office within the same state was issued to us on October 13, 2011, by the RoC. On the conversion of our Compan… |
| 6 | `Floor Price` | `PERSON_NAME` | 0.95 | …rket for the Equity Shares. The face value of the Equity Shares is ₹5 each. The Floor Price, Cap Price and Offer Pri… |
| 7 | `the Non-Institutional Portion` | `COMPANY_NAME` | 0.80 | …Non-Institutional Investors (“Non-Institutional Portion”) of which one-third of the Non-Institutional Portion shall … |
| 8 | `Syndicate` | `COMPANY_NAME` | 0.80 | …es of the Book Running Lead Managers and at the terminals of the members of the Syndicate and by intimation to Desig… |
| 9 | `sachin.gawade@hdfcbank.com` | `EMAIL` | 1.00 | Email: siddharth.jadhav@hdfcbank.com, sachin.gawade@hdfcbank.com eric.bacha@hdfcbank.com, tushar.gavankar@hdfcbank.co… |
| 10 | `KUSHAL HEGDE` | `PERSON_NAME` | 0.95 | OUR PROMOTERS: KUSHAL SUBBAYYA HEGDE, PUSHPA KUSHAL HEGDE, RAJESH KUSHAL HEGDE, ROHIT KUSHAL HEGDE, RAKHI GIRIJA SHET… |
| 11 | `Anchor Investors` | `COMPANY_NAME` | 0.80 | …consultation with the Book Running Lead Managers, may consider participation by Anchor Investors in accordance with … |
| 12 | `HDFC Bank Limited` | `COMPANY_NAME` | 0.80 | …ulations and with whom the Escrow Accounts have been opened, in this case being HDFC Bank Limited |
| 13 | `Statutory Auditors` | `COMPANY_NAME` | 0.80 | *As certified by Kirtane & Pandit LLP, Chartered Accountants, our Statutory Auditors, by way of their certificate dat… |
| 14 | `BID/OFFER PERIOD` | `COMPANY_NAME` | 0.80 | BID/OFFER PERIOD |
| 15 | `Kushal Hegde` | `PERSON_NAME` | 0.95 | Pushpa Kushal Hegde |
| 16 | `the Promoter Selling` | `COMPANY_NAME` | 0.80 | …er Document – Average cost of acquisition of Equity Shares by our Promoters and the Promoter Selling Shareholders” o… |
| 17 | `Statutory Auditors` | `COMPANY_NAME` | 0.80 | *As certified by Kirtane & Pandit LLP, Chartered Accountants, our Statutory Auditors, by way of their certificate dat… |
| 18 | `Kirtane & Pandit LLP` | `COMPANY_NAME` | 0.80 | *As certified by Kirtane & Pandit LLP, Chartered Accountants, our Statutory Auditors, by way of their certificate dat… |
| 19 | `U28129PN1979PLC141032` | `CIN` | 1.00 | KSH INTERNATIONAL LIMITED CORPORATE IDENTITY NUMBER: U28129PN1979PLC141032 |
| 20 | `the Life Insurance Companies and Pension Funds` | `COMPANY_NAME` | 0.80 | …le, at or above the Anchor Investor Allocation Price. Any under-subscription in the Life Insurance Companies and Pen… |
| 21 | `the Non-Institutional Portion` | `COMPANY_NAME` | 0.80 | …Non-Institutional Investors (“Non-Institutional Portion”) of which one-third of the Non-Institutional Portion shall … |
| 22 | `post-Offer Equity Share` | `COMPANY_NAME` | 0.80 | Percentage of post-Offer Equity Share capital (%) |
| 23 | `https://kshinternational.com/investor-relations/industry-report/.` | `URL` | 1.00 | …ARE Report is available on the website of our Company at the following weblink: https://kshinternational.com/investo… |
| 24 | `Kirtane & Pandit LLP` | `COMPANY_NAME` | 0.80 | *As certified by Kirtane & Pandit LLP, Chartered Accountants, our Statutory Auditors, by way of their certificate dat… |
| 25 | `Offer` | `PERSON_NAME` | 0.85 | 100% Book Built Offer |
| 26 | `the “Net QIB Portion` | `COMPANY_NAME` | 0.80 | …res shall be added to the QIB Portion (other than the Anchor Investor Portion) (the “Net QIB Portion”). Further, 5% … |
| 27 | `inter alia` | `COMPANY_NAME` | 0.80 | …and not jointly, assumes no responsibility for any other statements, including, inter alia, any and all of the state… |
| 28 | `Operations` | `COMPANY_NAME` | 0.80 | Revenue from Operations |
| 29 | `First Bidder` | `COMPANY_NAME` | 0.80 | First Bidder |
| 30 | `Kirtane & Pandit LLP` | `COMPANY_NAME` | 0.80 | *As certified by Kirtane & Pandit LLP, Chartered Accountants, our Statutory Auditors, by way of their certificate dat… |
| 31 | `Allottees` | `COMPANY_NAME` | 0.80 | of the Offer and credit of such Equity Shares to the demat account of the Allottees in accordance with the Basis of A… |
| 32 | `the Offer Price` | `COMPANY_NAME` | 0.80 | …e Equity Shares by way of the Book Building Process, as stated under “Basis for the Offer Price” on page 124, should… |
| 33 | `GWH` | `PERSON_NAME` | 0.85 | GWH |
| 34 | `DM Shetty` | `COMPANY_NAME` | 0.80 | Form 7B for transfer of shares to Kushal Hegde from DM Shetty and Gopal BO. |
| 35 | `Offer` | `PERSON_NAME` | 0.85 | 100% Book Built Offer |
| 36 | `KUSHAL SUBBAYYA HEGDE` | `PERSON_NAME` | 0.95 | OUR PROMOTERS: KUSHAL SUBBAYYA HEGDE, PUSHPA KUSHAL HEGDE, RAJESH KUSHAL HEGDE, ROHIT KUSHAL HEGDE, RAKHI GIRIJA SHE… |
| 37 | `5th Floor` | `COMPANY_NAME` | 0.80 | 163, 5th Floor, H.T.Parekh Marg Backbay Reclamation Churchgate, Mumbai – 400020 Telephone: 022… |
| 38 | `Bids` | `COMPANY_NAME` | 0.80 | …ll be reserved for Life Insurance Companies and Pension Funds, subject to valid Bids being received from domestic Mu… |
| 39 | `Taluka Khed, District Pune – 410 501` | `ADDRESS` | 0.85 | Taluka Khed, District Pune – 410 501 |
| 40 | `Syndicate` | `COMPANY_NAME` | 0.80 | …es of the Book Running Lead Managers and at the terminals of the members of the Syndicate and by intimation to Desig… |
| 41 | `the Promoter Selling Shareholders` | `COMPANY_NAME` | 0.80 | …er Document – Average cost of acquisition of Equity Shares by our Promoters and the Promoter Selling Shareholders” o… |
| 42 | `the Bid/Offer Closing Date` | `ADDRESS` | 0.70 | …nts available for inspection from the date of this Red Herring Prospectus until the Bid/Offer Closing Date, see “Mat… |
| 43 | `Offer` | `PERSON_NAME` | 0.85 | 100% Book Built Offer |
| 44 | `the Application Supported` | `COMPANY_NAME` | 0.80 | …cept Anchor Investors) shall mandatorily participate in this Offer only through the Application Supported by Blocked… |
| 45 | `Email` | `PERSON_NAME` | 0.85 | Email: cs.connect@kshinternational.com Telephone: + 91 20 45053237 |
| 46 | `Ahmednagar` | `ADDRESS` | 0.70 | Our manufacturing facility located at Supa Ahilyanagar (formerly Ahmednagar) in Maharashtra |
| 47 | `RAJESH KUSHAL HEGDE` | `PERSON_NAME` | 0.95 | OUR PROMOTERS: KUSHAL SUBBAYYA HEGDE, PUSHPA KUSHAL HEGDE, RAJESH KUSHAL HEGDE, ROHIT KUSHAL HEGDE, RAKHI GIRIJA SHET… |
| 48 | `Registrar of Companies` | `COMPANY_NAME` | 0.80 | …, pursuant to a certificate of incorporation dated July 30, 1979, issued by the Registrar of Companies, Maharashtra … |
| 49 | `the ASBA Forms` | `COMPANY_NAME` | 0.80 | Centres at which the Designated Intermediaries shall accept the ASBA Forms, i.e., Designated |
| 50 | `RAJESH KUSHAL HEGDE` | `PERSON_NAME` | 0.95 | OUR PROMOTERS: KUSHAL SUBBAYYA HEGDE, PUSHPA KUSHAL HEGDE, RAJESH KUSHAL HEGDE, ROHIT KUSHAL HEGDE, RAKHI GIRIJA SHET… |

---

## 5. Known Limitations

### Expected False Positives

- **City / State names as `ADDRESS`** — spaCy GPE entities include well-known  
  place names (e.g., *Mumbai*, *Maharashtra*) that are public information.
- **Financial dates as `DOB`** — prospectus documents contain many dates  
  (filing dates, AGM dates). The post-processor filters these with keyword  
  guards, but some may slip through.
- **Numeric sequences as `PHONE`** — certain STD codes or reference numbers  
  can superficially match 10-digit patterns.
- **Financial figures as `PIN_CODE`** — 6-digit monetary values near non-address  
  text are filtered, but the heuristic window (50 chars) may miss edge cases.

### Expected False Negatives

- **PII split across table cells** — the handler processes each cell as an  
  independent text block; names spanning a row header and data cell are missed.
- **Redacted-format PII** — if original text uses unusual spacing in PAN/CIN  
  (e.g., `AABCP 1234D`), the regex may not match.
- **Director addresses in footnotes** — some addresses appear as references  
  without standard Indian address structure, reducing address recall.
- **Uncommon name scripts** — spaCy `en_core_web_lg` may miss names written  
  in mixed Hindi-English transliteration.

---

## 6. Recommendations

| Priority | Recommendation |
|----------|---------------|
| High | **Investigate leaked PII** — see leaked samples in Section 1; these are verbatim original strings still present in the redacted document. |
| Medium | **Label 100 spans** as ground truth and run Mode 2 (`--ground-truth`) to measure true Precision/Recall/F1. |
| Medium | **Tighten PHONE regex** — reduce STD-code false positives by requiring adjacent context keywords (Tel., Ph., Mobile). |
| Low | **Upgrade to `en_core_web_trf`** (transformer NER) for better Indian personal name detection and fewer COMPANY_NAME false positives. |
| Low | **Expand address keywords** — add district names and Indian state capitals to improve PIN code context gating. |

---

*Report generated by the PII Redaction Evaluation Framework.*