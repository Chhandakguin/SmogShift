"""Official CAQM/CPCB/MoEF regulatory document ingestion, streaming size bounds, pypdf/HTML parsing, and freshness."""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

from pypdf import PdfReader
from io import BytesIO
import httpx

REGULATORY_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
REGULATORY_REFRESH_MINUTES = 15
REGULATORY_MAX_AGE_HOURS = 1
ALLOWED_OFFICIAL_DOMAINS = {"caqm.nic.in", "cpcb.nic.in", "moef.gov.in"}
MAX_DOCUMENT_BYTES = 10_000_000


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.chunks.append(data.strip())


def validate_official_url(official_url: str) -> None:
    """Enforce HTTPS and official regulatory domain allowlist."""
    parsed = urlparse(official_url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_OFFICIAL_DOMAINS:
        raise ValueError(f"Disallowed or non-HTTPS regulatory URL: {official_url}")


def fetch_caqm_document(
    official_url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    max_bytes: int = MAX_DOCUMENT_BYTES,
) -> dict[str, Any]:
    """Stream official regulatory HTML/PDF bytes, enforcing max_bytes BEFORE full buffering."""
    validate_official_url(official_url)
    hasher = hashlib.sha256()
    buf = bytearray()
    with httpx.Client(timeout=REGULATORY_TIMEOUT, transport=transport) as client:
        with client.stream("GET", official_url) as resp:
            resp.raise_for_status()
            content_len = resp.headers.get("Content-Length")
            if content_len is not None and int(content_len) > max_bytes:
                raise ValueError(f"Regulatory document Content-Length exceeds max_bytes ({content_len} > {max_bytes})")
            for chunk in resp.iter_bytes():
                if len(buf) + len(chunk) > max_bytes:
                    raise ValueError(f"Regulatory document stream exceeds max_bytes ({max_bytes})")
                buf.extend(chunk)
                hasher.update(chunk)
    return {
        "official_url": official_url,
        "content_bytes": bytes(buf),
        "document_hash": hasher.hexdigest(),
        "retrieved_at": datetime.now(timezone.utc),
        "verification_status": "pending",
    }


def extract_document_text(content_bytes: bytes, content_type: str = "html") -> str:
    """Parse HTML via html.parser or text-based PDF via pypdf."""
    if content_type == "pdf" or content_bytes.startswith(b"%PDF"):
        reader = PdfReader(BytesIO(content_bytes), strict=True)
        if reader.is_encrypted or len(reader.pages) > 200:
            raise ValueError("Encrypted or oversized PDF requires human review")
        pages = [page.extract_text() or "" for page in reader.pages]
        return re.sub(r"\s+", " ", " ".join(pages)).strip()

    parser = _HTMLTextExtractor()
    parser.feed(content_bytes.decode("utf-8", errors="replace"))
    parser.close()
    return re.sub(r"\s+", " ", " ".join(parser.chunks)).strip()


def is_regulatory_check_fresh(
    last_checked_at: datetime,
    *,
    now: datetime | None = None,
    max_age_hours: int = REGULATORY_MAX_AGE_HOURS,
) -> bool:
    """Return True if regulatory check is within max unchecked age; rejects naive or future timestamps."""
    if last_checked_at.tzinfo is None:
        last_checked_at = last_checked_at.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    if last_checked_at > ref:
        raise ValueError("last_checked_at cannot be in the future.")
    return (ref - last_checked_at) <= timedelta(hours=max_age_hours)
