"""
ecourts-scraper: Python library for fetching Indian court case data from eCourts.

Supports district courts (services.ecourts.gov.in) and high courts
(hcservices.ecourts.gov.in) with automatic CAPTCHA solving via OCR.
"""

from ecourts_scraper.scraper import fetch_case, fetch_by_cnr_district, fetch_by_cnr_high, CaseData
from ecourts_scraper.poll import run_poll, detect_changes, CaseUpdate

__version__ = "0.1.0"
__all__ = ["fetch_case", "fetch_by_cnr_district", "fetch_by_cnr_high", "CaseData", "run_poll", "detect_changes", "CaseUpdate"]
