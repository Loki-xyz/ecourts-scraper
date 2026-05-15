#!/usr/bin/env python3
"""eCourts CNR Scraper — fetch case details by CNR number.

See README.md for full documentation.
https://github.com/Loki-xyz/ecourts-scraper"

Supports both:
  - District courts (services.ecourts.gov.in/ecourtindia_v6)
  - High courts (hcservices.ecourts.gov.in)

Uses bharat-courts' OCR CAPTCHA solver for automatic captcha handling.

Usage:
    .venv/bin/python scraper.py <CNR> [--court district|high]
    .venv/bin/python scraper.py MHAU019999992015
    .venv/bin/python scraper.py DELHC00012342024 --court high
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ecourts")

# ---------------------------------------------------------------------------
# CAPTCHA solver (uses bharat-courts' built-in OCR)
# ---------------------------------------------------------------------------

_ocr_solver = None


def get_ocr_solver():
    global _ocr_solver
    if _ocr_solver is None:
        from bharat_courts.captcha.ocr import OCRCaptchaSolver
        _ocr_solver = OCRCaptchaSolver()
        log.info("Initialized OCR CAPTCHA solver")
    return _ocr_solver


async def solve_captcha_from_bytes(img_bytes: bytes) -> str:
    """Solve a CAPTCHA image using OCR."""
    solver = get_ocr_solver()
    # OCRCaptchaSolver expects a file path or bytes
    result = await solver.solve(img_bytes)
    log.info(f"CAPTCHA solved: '{result}'")
    return result


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class CaseData:
    cnr: str
    case_type: str = ""
    case_number: str = ""
    filing_number: str = ""
    registration_number: str = ""
    court_name: str = ""
    judge: str = ""
    petitioner: str = ""
    respondent: str = ""
    status: str = ""  # "Pending" / "Disposed"
    next_hearing_date: str = ""
    case_history: list[dict] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    under_section: str = ""
    act: str = ""
    first_party: str = ""
    second_party: str = ""
    raw_html: str = ""
    fetched_at: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("raw_html", None)
        return d

    def snapshot_hash(self) -> str:
        """Hash of key fields for change detection."""
        key = json.dumps({
            "status": self.status,
            "next_hearing_date": self.next_hearing_date,
            "orders": self.orders,
            "judge": self.judge,
        }, sort_keys=True)
        return hashlib.sha256(key.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# District Courts scraper (services.ecourts.gov.in)
# ---------------------------------------------------------------------------

DISTRICT_BASE = "https://services.ecourts.gov.in/ecourtindia_v6"
DISTRICT_ROOT = "https://services.ecourts.gov.in"


async def _get_district_session(client: httpx.AsyncClient) -> dict:
    """Load homepage, extract session tokens."""
    url = f"{DISTRICT_BASE}/?p=home/index&app_token="
    resp = await client.get(url, follow_redirects=True)
    resp.raise_for_status()

    # Extract app_token from hidden input
    soup = BeautifulSoup(resp.text, "lxml")
    token_input = soup.find("input", {"id": "app_token"})
    app_token = token_input["value"] if token_input else ""

    # Extract CAPTCHA image URL
    captcha_img = soup.find("img", {"id": "captcha_image"})
    if not captcha_img:
        # Try finding by src pattern
        captcha_img = soup.find("img", src=re.compile(r"securimage"))
    captcha_url = captcha_img["src"] if captcha_img else ""

    if not captcha_url.startswith("http"):
        captcha_url = f"{DISTRICT_ROOT}/{captcha_url.lstrip('/')}"

    return {"app_token": app_token, "captcha_url": captcha_url}


async def _solve_district_captcha(
    client: httpx.AsyncClient, captcha_url: str, max_retries: int = 3
) -> str:
    """Download and solve district court CAPTCHA."""
    for attempt in range(max_retries):
        try:
            # Add cache-busting
            sep = "&" if "?" in captcha_url else "?"
            url = f"{captcha_url}{sep}_t={int(time.time())}"
            resp = await client.get(url)
            resp.raise_for_status()
            captcha_text = await solve_captcha_from_bytes(resp.content)
            if captcha_text and len(captcha_text) >= 4:
                return captcha_text
        except Exception as e:
            log.warning(f"CAPTCHA solve attempt {attempt+1} failed: {e}")
        await asyncio.sleep(2)
    raise RuntimeError(f"Failed to solve CAPTCHA after {max_retries} attempts")


async def fetch_by_cnr_district(cnr: str, max_retries: int = 3) -> CaseData:
    """Fetch case details by CNR from district courts portal."""
    log.info(f"Fetching CNR {cnr} from district courts...")

    async with httpx.AsyncClient(timeout=30, verify=False) as client:
        for attempt in range(max_retries):
            try:
                session = await _get_district_session(client)
                app_token = session["app_token"]
                captcha_url = session["captcha_url"]

                captcha_text = await _solve_district_captcha(client, captcha_url)

                # Submit CNR search
                search_url = f"{DISTRICT_BASE}/?p=home/index&app_token="
                form_data = {
                    "cino": cnr.upper(),
                    "fcaptcha_code": captcha_text,
                }
                # The CNR search uses AJAX — submit form then call the AJAX endpoint
                await client.post(
                    search_url,
                    data=form_data,
                    follow_redirects=True,
                )

                # AJAX endpoint returns JSON with case HTML in casetype_list
                ajax_url = f"{DISTRICT_BASE}/?p=cnr_status/viewCNRHistory/"
                ajax_resp = await client.post(
                    ajax_url,
                    data={
                        "cino": cnr.upper(),
                        "ajax_req": "true",
                        "app_token": app_token,
                    },
                )
                ajax_resp.raise_for_status()

                ajax_json = ajax_resp.json()
                html = ajax_json.get("casetype_list", "")

                # Check for error messages
                if "does not exist" in html.lower() or "does not exists" in html.lower():
                    raise ValueError(f"CNR {cnr} does not exist on eCourts")
                if "invalid captcha" in html.lower():
                    raise ValueError("Invalid CAPTCHA — retrying")

                return _parse_district_response(cnr, html)

            except Exception as e:
                log.warning(f"Attempt {attempt+1} failed: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(3 * (attempt + 1))

    raise RuntimeError(f"Failed to fetch CNR {cnr} after {max_retries} attempts")


def _parse_district_response(cnr: str, html: str) -> CaseData:
    """Parse district court CNR search response.
    
    The AJAX endpoint returns HTML with case details in a structured format:
    - Case type/number/filing info
    - Case status (first hearing, next hearing, stage, judge)
    - Parties (petitioner/respondent with advocates)
    - Acts and sections
    - Processes
    - Case history table
    """
    soup = BeautifulSoup(html, "lxml")
    case = CaseData(cnr=cnr, fetched_at=datetime.now().isoformat())

    text = soup.get_text(" ", strip=True)

    # --- Extract from table cells (primary method) ---
    tables = soup.find_all("table")
    for table in tables:
        rows = table.find_all("tr")
        for row in rows:
            cells = row.find_all(["td", "th"])
            if len(cells) >= 2:
                label = cells[0].get_text(strip=True).lower().rstrip(":")
                value = cells[1].get_text(strip=True)
                if not value:
                    continue
                if "case type" in label:
                    case.case_type = case.case_type or value
                elif "case no" in label or "case number" in label:
                    case.case_number = case.case_number or value
                elif "filing number" in label:
                    case.filing_number = case.filing_number or value
                elif "registration number" in label:
                    case.registration_number = case.registration_number or value
                elif "judge" in label or "court number" in label:
                    case.judge = case.judge or value
                elif "status" in label and "case" in label:
                    case.status = case.status or value
                elif "first hearing" in label:
                    pass  # captured below
                elif "next hearing" in label or "next date" in label:
                    case.next_hearing_date = case.next_hearing_date or value
                elif "petitioner" in label:
                    case.petitioner = case.petitioner or value
                elif "respondent" in label:
                    case.respondent = case.respondent or value
                elif "under section" in label:
                    case.under_section = case.under_section or value
                elif label in ("act", "under act(s)"):
                    case.act = case.act or value
                elif "court name" in label or "establishment" in label:
                    case.court_name = case.court_name or value

    # --- Regex fallback for key fields from text ---
    if not case.case_type:
        m = re.search(r"Case Type\s+(.+?)(?:\s+Filing|\s+Case|\s+Registration)", text)
        if m: case.case_type = m.group(1).strip()

    if not case.case_number:
        m = re.search(r"Case Number\s+(\d+/\d{4})", text)
        if m: case.case_number = m.group(1).strip()

    if not case.filing_number:
        m = re.search(r"Filing Number\s+([\d/]+)", text)
        if m: case.filing_number = m.group(1).strip()

    if not case.next_hearing_date:
        m = re.search(r"Next Hearing Date\s+([\d\w\s]+(?:20\d{2}))", text)
        if m: case.next_hearing_date = m.group(1).strip()

    if not case.status:
        m = re.search(r"Case Stage\s+(\w+)", text)
        if m: case.status = m.group(1).strip()

    # Extract judge more cleanly
    if not case.judge or "Petitioner" in case.judge:
        m = re.search(r"Court Number and Judge\s+([\d\-]+\s+[A-Z\s]+?)(?:\s+Petitioner)", text)
        if m: case.judge = m.group(1).strip()

    # Extract petitioner/respondent from labeled sections
    if not case.petitioner or "Advocate" in case.petitioner:
        m = re.search(r"Petitioner and Advocate\s+(.+?)(?:\s+Respondent and Advocate)", text, re.DOTALL)
        if m: 
            raw = m.group(1).strip()
            # Clean: take just names, drop "Advocate- xxx"
            case.petitioner = re.sub(r"\s*Advocate[-\s]+[^\d)]*", "", raw).strip()

    if not case.respondent or "Advocate" in case.respondent:
        m = re.search(r"Respondent and Advocate\s+(.+?)(?:\s+Acts Under Act)", text, re.DOTALL)
        if m:
            raw = m.group(1).strip()
            case.respondent = re.sub(r"\s*Advocate[-\s]+[^\d)]*", "", raw).strip()

    # Extract acts
    if not case.act:
        m = re.search(r"Under Act\(s\)\s+Under Section\(s\)\s+(.+?)\s+\d+", text)
        if m:
            act = m.group(1).strip()
            if act and "Under Section" not in act:
                case.act = act
    if not case.under_section:
        m = re.search(r"Under Section\(s\)\s+.+?\s+(\d+(?:,\s*\d+)*)", text)
        if m:
            section = m.group(1).strip()
            if section and section != case.act:
                case.under_section = section

    # Extract case history from table
    for table in tables:
        rows = table.find_all("tr")
        header_found = False
        for row in rows:
            cells = row.find_all(["td", "th"])
            cell_texts = [c.get_text(strip=True) for c in cells]
            # Detect header row
            if any("hearing date" in t.lower() for t in cell_texts):
                header_found = True
                continue
            if header_found and len(cells) >= 3:
                case.case_history.append({
                    "judge": cell_texts[0] if len(cell_texts) > 0 else "",
                    "business_date": cell_texts[1] if len(cell_texts) > 1 else "",
                    "hearing_date": cell_texts[2] if len(cell_texts) > 2 else "",
                    "purpose": cell_texts[3] if len(cell_texts) > 3 else "",
                })

    case.raw_html = html
    return case

# ---------------------------------------------------------------------------
# High Courts scraper (hcservices.ecourts.gov.in)
# ---------------------------------------------------------------------------

HC_BASE = "https://hcservices.ecourts.gov.in/hcservices"


async def _get_hc_session(client: httpx.AsyncClient) -> dict:
    """Load HC homepage, extract session tokens."""
    url = f"{HC_BASE}/main.php"
    resp = await client.get(url, follow_redirects=True)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")
    token_input = soup.find("input", {"id": "app_token"})
    app_token = token_input["value"] if token_input else ""

    captcha_img = soup.find("img", {"id": "captcha_image"})
    if not captcha_img:
        captcha_img = soup.find("img", src=re.compile(r"securimage"))
    captcha_url = captcha_img["src"] if captcha_img else ""
    if captcha_url and not captcha_url.startswith("http"):
        captcha_url = f"{HC_BASE}/{captcha_url.lstrip('/')}"

    return {"app_token": app_token, "captcha_url": captcha_url}


async def fetch_by_cnr_high(cnr: str, max_retries: int = 3) -> CaseData:
    """Fetch case details by CNR from high courts portal."""
    log.info(f"Fetching CNR {cnr} from high courts...")

    async with httpx.AsyncClient(timeout=30, verify=False) as client:
        for attempt in range(max_retries):
            try:
                session = await _get_hc_session(client)
                captcha_url = session["captcha_url"]
                app_token = session["app_token"]

                captcha_text = await _solve_district_captcha(client, captcha_url)

                # HC CNR search endpoint
                search_url = f"{HC_BASE}/cases_qry/index_qry.php?action_code=showRecords"
                form_data = {
                    "caseStatusSearchType": "CScaseNumber",
                    "captcha": captcha_text,
                    "cino": cnr.upper(),
                    "app_token": app_token,
                }
                resp = await client.post(
                    search_url,
                    data=form_data,
                    follow_redirects=True,
                )
                resp.raise_for_status()

                return _parse_hc_response(cnr, resp.text)

            except Exception as e:
                log.warning(f"HC attempt {attempt+1} failed: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(3 * (attempt + 1))

    raise RuntimeError(f"Failed to fetch CNR {cnr} from HC after {max_retries} attempts")


def _parse_hc_response(cnr: str, html: str) -> CaseData:
    """Parse high court response — similar structure to district."""
    # Reuse district parser since HTML structure is similar
    return _parse_district_response(cnr, html)


# ---------------------------------------------------------------------------
# Unified entry point
# ---------------------------------------------------------------------------

async def fetch_case(cnr: str, court_level: str = "district", max_retries: int = 3) -> CaseData:
    """Fetch case by CNR. Auto-detect court level if not specified."""
    cnr = cnr.upper().strip()
    if len(cnr) != 16:
        log.warning(f"CNR '{cnr}' is {len(cnr)} chars (expected 16). Proceeding anyway...")

    if court_level == "high":
        return await fetch_by_cnr_high(cnr, max_retries)
    elif court_level == "district":
        return await fetch_by_cnr_district(cnr, max_retries)
    else:
        # Try district first, fall back to high
        try:
            return await fetch_by_cnr_district(cnr, max_retries)
        except Exception as e:
            log.info(f"District court failed ({e}), trying high courts...")
            return await fetch_by_cnr_high(cnr, max_retries)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Fetch case details by CNR number")
    parser.add_argument("cnr", help="16-digit CNR number")
    parser.add_argument(
        "--court",
        choices=["district", "high", "auto"],
        default="auto",
        help="Court level (default: auto-detect)",
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    parser.add_argument("--retries", type=int, default=3, help="Max retries")
    args = parser.parse_args()

    court = args.court if args.court != "auto" else "district"
    result = asyncio.run(fetch_case(args.cnr, court, args.retries))

    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"\n{'='*60}")
        print(f"  CNR: {result.cnr}")
        print(f"  Court: {result.court_name or 'N/A'}")
        print(f"  Case: {result.case_type} {result.case_number}")
        print(f"  Status: {result.status or 'N/A'}")
        print(f"  Judge: {result.judge or 'N/A'}")
        print(f"  Petitioner: {result.petitioner or 'N/A'}")
        print(f"  Respondent: {result.respondent or 'N/A'}")
        print(f"  Next Hearing: {result.next_hearing_date or 'N/A'}")
        print(f"  Under Section: {result.under_section or 'N/A'}")
        print(f"  Act: {result.act or 'N/A'}")
        print(f"  Fetched: {result.fetched_at}")
        print(f"  Snapshot Hash: {result.snapshot_hash()}")
        if result.case_history:
            print(f"\n  Case History ({len(result.case_history)} entries):")
            for h in result.case_history[:5]:
                print(f"    {h.get('hearing_date','')} — {h.get('purpose','')} ({h.get('judge','')})")
        print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
