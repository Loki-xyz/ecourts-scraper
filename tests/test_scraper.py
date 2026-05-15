"""Tests for ecourts_scraper."""

import pytest
from ecourts_scraper.scraper import CaseData, _parse_district_response


class TestCaseData:
    def test_snapshot_hash_deterministic(self):
        """Same data produces same hash."""
        a = CaseData(cnr="TSHC010035102024", status="Pending", next_hearing_date="23 June 2026")
        b = CaseData(cnr="TSHC010035102024", status="Pending", next_hearing_date="23 June 2026")
        assert a.snapshot_hash() == b.snapshot_hash()

    def test_snapshot_hash_changes_on_status(self):
        """Different status produces different hash."""
        a = CaseData(cnr="TSHC010035102024", status="Pending")
        b = CaseData(cnr="TSHC010035102024", status="Disposed")
        assert a.snapshot_hash() != b.snapshot_hash()

    def test_to_dict_excludes_raw_html(self):
        c = CaseData(cnr="TEST", raw_html="<div>test</div>")
        d = c.to_dict()
        assert "raw_html" not in d
        assert d["cnr"] == "TEST"

    def test_to_dict_preserves_all_fields(self):
        c = CaseData(
            cnr="TEST",
            case_type="Writ Petition",
            case_number="WP/123/2024",
            status="Pending",
            judge="Hon. Justice Test",
        )
        d = c.to_dict()
        assert d["case_type"] == "Writ Petition"
        assert d["case_number"] == "WP/123/2024"
        assert d["judge"] == "Hon. Justice Test"


class TestParsing:
    def test_parse_empty_html(self):
        """Empty HTML should return CaseData with defaults."""
        result = _parse_district_response("TEST12345678901", "")
        assert result.cnr == "TEST12345678901"
        assert result.case_type == ""
        assert result.status == ""

    def test_parse_invalid_captcha_html(self):
        """Invalid captcha response should be parseable."""
        html = "<div>Invalid Captcha Code</div>"
        result = _parse_district_response("TEST12345678901", html)
        assert result.cnr == "TEST12345678901"
