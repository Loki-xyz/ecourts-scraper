# ecourts-scraper

Python library for fetching Indian court case data from [eCourts](https://ecourts.gov.in) by CNR number.

Supports **district courts** (`services.ecourts.gov.in`) and **high courts** (`hcservices.ecourts.gov.in`) with automatic CAPTCHA solving via OCR.

## Features

- **CNR-based case lookup** — fetch any case by its 16-digit Case Number Register (CNR) code
- **Auto CAPTCHA solving** — OCR solver handles eCourts securimage CAPTCHAs (>95% accuracy)
- **District + High courts** — single API handles both portals
- **Case tracking / polling** — detect hearing date changes, new orders, status changes
- **Change detection** — snapshot diffing with configurable field-level tracking
- **CLI + library** — use as a command-line tool or import as a Python package

## Installation

```bash
# Clone the repo
git clone https://github.com/Loki-xyz/ecourts-scraper.git
cd ecourts-scraper

# Create venv and install
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quick Start

### Fetch a single case

```python
import asyncio
from ecourts_scraper import fetch_case

async def main():
    case = await fetch_case("TSHC010035102024")
    print(f"Case: {case.case_type} {case.case_number}")
    print(f"Status: {case.status}")
    print(f"Judge: {case.judge}")
    print(f"Next hearing: {case.next_hearing_date}")
    print(f"Petitioner: {case.petitioner}")
    print(f"Respondent: {case.respondent}")

asyncio.run(main())
```

### CLI usage

```bash
# Single CNR lookup
ecourts-scraper TSHC010035102024

# JSON output
ecourts-scraper TSHC010035102024 --json

# Specify court level
ecourts-scraper DELHC00012342024 --court high
```

### Poll multiple cases

```python
import asyncio
from ecourts_scraper import run_poll

async def main():
    cases = [
        {"cnr": "TSHC010035102024", "label": "K. Ramesh vs Seemita Jain"},
        {"cnr": "MHAU019999992015", "label": "Sample case"},
    ]
    updates = await run_poll(cases)
    for u in updates:
        print(f"{u.title}")

asyncio.run(main())
```

### CLI poller

```bash
# One-shot check of all cases in cases.json
ecourts-poll --once

# Poll every 5 minutes
ecourts-poll --interval 300

# Custom cases file
ecourts-poll --cases my_cases.json --interval 600
```

## How It Works

### 1. Session & CAPTCHA

eCourts requires a session token (`app_token`) and CAPTCHA verification for every search:

```
GET /ecourtindia_v6/?p=home/index&app_token=
  → HTML with <input id="app_token"> + <img id="captcha_image">
```

The CAPTCHA is a securimage PHP-generated image with 5 alphanumeric characters. The OCR solver (`bharat-courts`) handles this automatically.

### 2. CNR Search (District Courts)

```
POST /ecourtindia_v6/?p=home/index
  → Set captcha session

POST /ecourtindia_v6/?p=cnr_status/viewCNRHistory/
  → JSON with "casetype_list" containing case HTML
```

### 3. CNR Search (High Courts)

```
POST /hcservices/cases_qry/index_qry.php?action_code=showRecords
  → HTML response with case details
```

### 4. Parsing

The response HTML is parsed with BeautifulSoup to extract:

| Field | Description |
|-------|-------------|
| `case_type` | e.g., "Appeal Suit", "Writ Petition" |
| `case_number` | e.g., "AS/208/2024" |
| `filing_number` | Court filing number |
| `registration_number` | Registration number |
| `status` | "Pending" / "Disposed" |
| `next_hearing_date` | Next scheduled hearing |
| `judge` | Assigned judge |
| `petitioner` | First party |
| `respondent` | Second party |
| `under_section` | IPC/legal sections |
| `act` | Applicable act(s) |
| `case_history` | List of hearing records |
| `orders` | List of court orders |

## Case Tracking (Poller)

The poller saves snapshots of each case and detects changes between polls:

- **Status change** — case goes from Pending to Disposed (or vice versa)
- **Next hearing date changed** — hearing rescheduled
- **New order passed** — new court order available
- **Judge changed** — case reassigned
- **Any data change** — fallback via snapshot hash comparison

Updates are logged to `snapshots/updates_log.jsonl`.

### cases.json format

```json
{
  "cases": [
    {
      "cnr": "TSHC010035102024",
      "label": "Human-readable name",
      "court_level": "district",
      "notes": "Optional notes"
    }
  ]
}
```

## Rate Limiting

eCourts aggressively rate-limits requests. The library includes:

- **5-second delay** between cases during polling
- **3-9 second exponential backoff** on failures (up to 3 retries)
- **CAPTCHA retry** with fresh session on solve failures

For production use with many cases, consider:
- Running polls during off-peak hours (early morning / late night)
- Using a VPS in India for lower latency
- Distributing requests across multiple IPs if needed

## Project Structure

```
ecourts-scraper/
├── ecourts_scraper/
│   ├── __init__.py        # Package exports
│   ├── __main__.py        # python -m ecourts_scraper
│   ├── scraper.py         # Core scraper (CNR fetch + parsing)
│   └── poll.py            # Polling engine + change detection
├── tests/
│   ├── test_scraper.py    # Unit tests
│   └── test_quick.py      # Import + CAPTCHA smoke test
├── cases.json             # Example cases config
├── snapshots/             # Saved case snapshots (gitignored)
├── pyproject.toml         # Package config
├── README.md              # This file
└── LICENSE                # MIT
```

## API Reference

### `ecourts_scraper.scraper`

```python
async def fetch_case(cnr: str, court_level: str = "district", max_retries: int = 3) -> CaseData
```
Fetch case by CNR. Auto-detects court level if set to "auto".

```python
async def fetch_by_cnr_district(cnr: str, max_retries: int = 3) -> CaseData
```
Fetch from district courts portal.

```python
async def fetch_by_cnr_high(cnr: str, max_retries: int = 3) -> CaseData
```
Fetch from high courts portal.

### `ecourts_scraper.poll`

```python
async def run_poll(cases: list[dict]) -> list[CaseUpdate]
```
Poll all cases, save snapshots, return detected updates.

```python
def detect_changes(cnr: str, old: dict | None, new: CaseData) -> list[CaseUpdate]
```
Compare old snapshot with new data and return changes.

### `CaseData` fields

```python
@dataclass
class CaseData:
    cnr: str
    case_type: str
    case_number: str
    filing_number: str
    registration_number: str
    court_name: str
    judge: str
    petitioner: str
    respondent: str
    status: str           # "Pending" / "Disposed"
    next_hearing_date: str
    case_history: list[dict]
    orders: list[dict]
    under_section: str
    act: str
    fetched_at: str
```

### `CaseUpdate` fields

```python
@dataclass
class CaseUpdate:
    cnr: str
    update_type: str      # hearing_scheduled, order_passed, status_change, etc.
    title: str
    description: str
    old_value: str
    new_value: str
    detected_at: str
```

## Dependencies

- **httpx** — async HTTP client
- **beautifulsoup4[lxml]** — HTML parsing
- **bharat-courts[ocr]** — OCR-based CAPTCHA solver

## Limitations

- eCourts HTML structure may change without notice (mitigated by regex fallback parsing)
- Rate limiting: aggressive throttling for bulk operations (~2s minimum between requests)
- CAPTCHA OCR accuracy is ~95% — some retries needed
- Some older cases may have incomplete data on eCourts

## License

MIT
