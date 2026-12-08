"""B03 Wave 2 targeted tests for CAQM ingestion, PyMuPDF/HTML parsing, freshness, and eligibility."""

from datetime import datetime, timedelta, timezone

import pymupdf
import httpx
import pytest

from smogshift.services.eligibility import evaluate_task_eligibility
from smogshift.services.regulatory import (
    extract_document_text,
    fetch_caqm_document,
    is_regulatory_check_fresh,
)


def test_caqm_document_fetch_allowlist_and_streaming_limit() -> None:
    """Verify HTTPS allowlist, streaming max_bytes, and pending verification status."""
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-1.4 CAQM Order"))
    doc = fetch_caqm_document("https://caqm.nic.in/order.pdf", transport=transport)
    assert doc["verification_status"] == "pending"
    assert len(doc["document_hash"]) == 64

    with pytest.raises(ValueError, match="Disallowed or non-HTTPS"):
        fetch_caqm_document("http://caqm.nic.in/order.pdf")
    with pytest.raises(ValueError, match="Disallowed or non-HTTPS"):
        fetch_caqm_document("https://evil.example.com/order.pdf")

    oversized_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"Content-Length": "99999999"}, content=b"x")
    )
    with pytest.raises(ValueError, match="Content-Length exceeds max_bytes"):
        fetch_caqm_document("https://caqm.nic.in/big.pdf", transport=oversized_transport, max_bytes=1024)


def test_genuine_html_and_pymupdf_pdf_extraction() -> None:
    """Verify HTMLParser extraction and genuine PyMuPDF (fitz) PDF text extraction."""
    html_text = extract_document_text(b"<html><body><script>bad()</script><p>CAQM Order IV</p></body></html>", "html")
    assert html_text == "CAQM Order IV"

    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "CAQM GRAP-IV Order")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    assert extract_document_text(pdf_bytes, "pdf") == "CAQM GRAP-IV Order"


def test_regulatory_freshness_ttl() -> None:
    """Verify 1h max unchecked age default and future timestamp rejection."""
    now = datetime.now(timezone.utc)
    assert is_regulatory_check_fresh(now - timedelta(minutes=59), now=now) is True
    assert is_regulatory_check_fresh(now - timedelta(minutes=61), now=now) is False
    with pytest.raises(ValueError, match="future"):
        is_regulatory_check_fresh(now + timedelta(minutes=5), now=now)


def test_eligibility_fail_closed_invariants() -> None:
    """Verify stale, unverified, conflicting, unknown applicability, unverified exemption, and unknown effect fail closed."""
    assert evaluate_task_eligibility(
        task_id="T1", task_category="excavation", zone_type="outdoor", regulatory_fresh=False, rules=[]
    )["status"] == "review"

    assert evaluate_task_eligibility(
        task_id="T1",
        task_category="excavation",
        zone_type="outdoor",
        jurisdiction_id="DELHI_NCR",
        regulatory_fresh=True,
        rules=[{"rule_id": "R1", "jurisdiction_id": "DELHI_NCR", "task_category": "excavation", "applicable_zone_types": ["outdoor"], "verification_status": "pending"}],
    )["status"] == "review"

    assert evaluate_task_eligibility(
        task_id="T1",
        task_category="excavation",
        zone_type="outdoor",
        jurisdiction_id="DELHI_NCR",
        regulatory_fresh=True,
        rules=[
            {
                "rule_id": "R2",
                "jurisdiction_id": "DELHI_NCR",
                "task_category": "excavation",
                "applicable_zone_types": ["outdoor"],
                "verification_status": "verified",
                "activation_status": "active",
                "effect": "prohibit",
            }
        ],
    )["status"] == "prohibited"

    assert evaluate_task_eligibility(
        task_id="T2",
        task_category="masonry",
        zone_type="outdoor",
        regulatory_fresh=True,
        rules=[],
        forecast_pm25=450.0,
    )["status"] == "review"

    assert evaluate_task_eligibility(
        task_id="T1",
        task_category="excavation",
        zone_type="outdoor",
        jurisdiction_id="DELHI_NCR",
        regulatory_fresh=True,
        rules=[
            {
                "rule_id": "R_EX",
                "jurisdiction_id": "DELHI_NCR",
                "task_category": "excavation",
                "applicable_zone_types": ["outdoor"],
                "verification_status": "verified",
                "activation_status": "active",
                "exempted": True,
                "exemption_verified": False,
                "effect": "prohibit",
            }
        ],
    )["status"] == "review"

    assert evaluate_task_eligibility(
        task_id="T1",
        task_category="excavation",
        zone_type="outdoor",
        jurisdiction_id="DELHI_NCR",
        regulatory_fresh=True,
        rules=[
            {
                "rule_id": "R_UNK",
                "jurisdiction_id": "DELHI_NCR",
                "task_category": "excavation",
                "applicable_zone_types": ["outdoor"],
                "verification_status": "verified",
                "activation_status": "active",
                "effect": "unknown_effect",
            }
        ],
    )["status"] == "review"
