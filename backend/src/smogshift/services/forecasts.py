"""Open-Meteo CAMS Global forecast ingestion, local-window timestamp normalization, and freshness."""

import hashlib
import json
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
MAX_RETRIES = 2
OVERALL_BUDGET_SECONDS = 30.0
FORECAST_REFRESH_MINUTES = 30
FORECAST_MAX_AGE_HOURS = 2
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
VALID_PM25_UNITS = {"ug/m3", "μg/m³", "µg/m³"}


def _bounded_timeout(remaining: float) -> httpx.Timeout:
    return httpx.Timeout(
        connect=min(5.0, remaining),
        read=min(10.0, remaining),
        write=min(5.0, remaining),
        pool=min(5.0, remaining),
    )


def fetch_open_meteo_forecast(
    latitude: float,
    longitude: float,
    *,
    transport: httpx.BaseTransport | None = None,
    budget_seconds: float = OVERALL_BUDGET_SECONDS,
) -> dict[str, Any]:
    """Fetch hourly PM2.5 forecast from Open-Meteo (cams_global) enforcing overall deadline."""
    url = "https://air-quality-api.open-meteo.com/v1/air-quality"
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": "pm2_5",
        "domains": "cams_global",
        "timezone": "UTC",
    }

    deadline = time.monotonic() + budget_seconds
    last_exc: Exception | None = None
    for attempt in range(MAX_RETRIES + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Open-Meteo fetch exceeded overall deadline.")
        try:
            with httpx.Client(timeout=_bounded_timeout(remaining), transport=transport) as client:
                resp = client.get(url, params=params)
                if time.monotonic() > deadline:
                    raise TimeoutError("Open-Meteo fetch exceeded overall deadline.")
                if resp.status_code in RETRYABLE_STATUS_CODES:
                    raise httpx.HTTPStatusError("Retryable status", request=resp.request, response=resp)
                resp.raise_for_status()
                payload = resp.json()
                raw_hash = hashlib.sha256(
                    json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                return {
                    "payload": payload,
                    "raw_payload_hash": raw_hash,
                    "source_url": str(resp.url),
                    "model_name": "cams_global",
                    "requested_lat": latitude,
                    "requested_lon": longitude,
                    "fetched_at": datetime.now(timezone.utc),
                }
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in RETRYABLE_STATUS_CODES:
                raise
            if attempt < MAX_RETRIES:
                sleep_for = min(0.2 * (attempt + 1), max(0.0, deadline - time.monotonic()))
                if sleep_for > 0:
                    time.sleep(sleep_for)
    raise RuntimeError(f"Open-Meteo fetch failed after {MAX_RETRIES + 1} attempts: {last_exc}")


def normalize_open_meteo_payload(
    payload: dict[str, Any],
    *,
    horizon_start_local: datetime,
    timezone_name: str,
    slot_count: int = 48,
) -> list[dict[str, Any]]:
    """Normalize timestamped UTC Open-Meteo hourly PM2.5 into the requested local planning window."""
    if horizon_start_local.tzinfo is None:
        raise ValueError("horizon_start_local must be timezone-aware.")
    target_tz = ZoneInfo(timezone_name)

    unit = payload.get("hourly_units", {}).get("pm2_5")
    if unit not in VALID_PM25_UNITS:
        raise ValueError(f"Unresolved or unsupported PM2.5 unit: {unit!r}")

    tz_name = payload.get("timezone")
    if tz_name not in {"UTC", "GMT"}:
        raise ValueError(f"Expected UTC forecast timezone, got {tz_name!r}")

    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    values = hourly.get("pm2_5", [])
    if len(times) != len(values) or not times:
        raise ValueError("Forecast hourly time/value arrays are missing or mismatched.")

    hourly_by_utc: dict[datetime, float | None] = {}
    for ts_str, val in zip(times, values):
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        if dt_utc in hourly_by_utc:
            raise ValueError(f"Duplicate forecast timestamp: {ts_str}")
        hourly_by_utc[dt_utc] = val

    slots: list[dict[str, Any]] = []
    for slot_idx in range(slot_count):
        slot_local = horizon_start_local.astimezone(target_tz) + timedelta(minutes=30 * slot_idx)
        slot_end_local = slot_local + timedelta(minutes=30)
        hour_utc = slot_local.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        if hour_utc not in hourly_by_utc:
            raise ValueError(f"Forecast missing coverage for local slot {slot_local.isoformat()}")
        val = hourly_by_utc[hour_utc]
        if val is None or not math.isfinite(val) or val < 0:
            slots.append(
                {
                    "slot_index": slot_idx,
                    "valid_from": slot_local.isoformat(),
                    "valid_until": slot_end_local.isoformat(),
                    "concentration": None,
                    "quality_status": "missing",
                }
            )
        else:
            slots.append(
                {
                    "slot_index": slot_idx,
                    "valid_from": slot_local.isoformat(),
                    "valid_until": slot_end_local.isoformat(),
                    "concentration": float(val),
                    "quality_status": "valid",
                }
            )
    return slots


def is_forecast_fresh(
    fetched_at: datetime,
    *,
    now: datetime | None = None,
    max_age_hours: int = FORECAST_MAX_AGE_HOURS,
) -> bool:
    """Return True if forecast is within max unchecked age; rejects naive or future timestamps."""
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    if fetched_at > ref:
        raise ValueError("fetched_at cannot be in the future.")
    return (ref - fetched_at) <= timedelta(hours=max_age_hours)
