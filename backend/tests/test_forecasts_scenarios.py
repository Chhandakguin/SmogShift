"""B03 Wave 1 targeted tests for Open-Meteo ingestion, local-window normalization, deadline, scenarios, and V01."""

import math
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from smogshift.services.forecasts import (
    fetch_open_meteo_forecast,
    is_forecast_fresh,
    normalize_open_meteo_payload,
)
from smogshift.services.scenarios import (
    detect_dominated_and_duplicate_scenarios,
    generate_uncertainty_scenarios,
)


def test_open_meteo_mocked_fetch_and_deadline() -> None:
    """Verify Open-Meteo fetch with cams_global, SHA-256 hash, and 0s deadline enforcement."""
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"hourly": {"pm2_5": [120.0, None]}})
    )
    res = fetch_open_meteo_forecast(28.6139, 77.2090, transport=transport)
    assert res["model_name"] == "cams_global"
    assert len(res["raw_payload_hash"]) == 64

    with pytest.raises(TimeoutError, match="deadline"):
        fetch_open_meteo_forecast(28.6139, 77.2090, transport=transport, budget_seconds=0.0)


def test_normalize_local_window_duplicate_and_unit_rejection() -> None:
    """Verify UTC->local window mapping, duplicate timestamp rejection, and unresolved unit rejection."""
    horizon_ist = datetime.fromisoformat("2026-12-08T05:30:00+05:30")  # == 2026-12-08T00:00:00Z
    payload = {
        "timezone": "UTC",
        "hourly_units": {"pm2_5": "ug/m3"},
        "hourly": {
            "time": ["2026-12-08T00:00Z", "2026-12-08T01:00Z"],
            "pm2_5": [150.0, None],
        },
    }
    slots = normalize_open_meteo_payload(
        payload, horizon_start_local=horizon_ist, timezone_name="Asia/Kolkata", slot_count=4
    )
    assert len(slots) == 4
    assert slots[0]["concentration"] == 150.0 and slots[0]["quality_status"] == "valid"
    assert slots[2]["concentration"] is None and slots[2]["quality_status"] == "missing"

    dup_payload = {
        "timezone": "UTC",
        "hourly_units": {"pm2_5": "ug/m3"},
        "hourly": {"time": ["2026-12-08T00:00Z", "2026-12-08T00:00Z"], "pm2_5": [100.0, 110.0]},
    }
    with pytest.raises(ValueError, match="Duplicate forecast timestamp"):
        normalize_open_meteo_payload(dup_payload, horizon_start_local=horizon_ist, timezone_name="Asia/Kolkata", slot_count=2)

    bad_unit_payload = {
        "timezone": "UTC",
        "hourly_units": {},
        "hourly": {"time": ["2026-12-08T00:00Z"], "pm2_5": [100.0]},
    }
    with pytest.raises(ValueError, match="Unresolved or unsupported PM2.5 unit"):
        normalize_open_meteo_payload(bad_unit_payload, horizon_start_local=horizon_ist, timezone_name="Asia/Kolkata", slot_count=2)


def test_normalize_pm25_slots_no_zero_fill_and_nan() -> None:
    """Verify missing/negative/NaN/Inf values are preserved as missing without zero-fill (H35)."""
    horizon_ist = datetime.fromisoformat("2026-12-08T05:30:00+05:30")
    payload = {
        "timezone": "UTC",
        "hourly_units": {"pm2_5": "ug/m3"},
        "hourly": {
            "time": [
                "2026-12-08T00:00Z",
                "2026-12-08T01:00Z",
                "2026-12-08T02:00Z",
                "2026-12-08T03:00Z",
                "2026-12-08T04:00Z",
            ],
            "pm2_5": [150.0, None, -5.0, math.nan, math.inf],
        },
    }
    slots = normalize_open_meteo_payload(
        payload, horizon_start_local=horizon_ist, timezone_name="Asia/Kolkata", slot_count=10
    )
    assert slots[0]["concentration"] == 150.0
    assert all(s["concentration"] is None and s["quality_status"] == "missing" for s in slots[2:])


def test_forecast_freshness_ttl_and_future_rejected() -> None:
    """Verify 2h max unchecked age default and future timestamp rejection."""
    now = datetime.now(timezone.utc)
    assert is_forecast_fresh(now - timedelta(hours=1, minutes=59), now=now) is True
    assert is_forecast_fresh(now - timedelta(hours=2, minutes=1), now=now) is False
    with pytest.raises(ValueError, match="future"):
        is_forecast_fresh(now + timedelta(minutes=5), now=now)


def test_scenarios_v01_and_negative_rejection() -> None:
    """Verify 5 deterministic scenarios, V01 dominance, unequal coverage, and negative conc rejection."""
    scenarios = generate_uncertainty_scenarios([100.0, 120.0, 140.0, 110.0])
    assert [s["scenario_name"] for s in scenarios] == [
        "base",
        "earlier_peak",
        "delayed_peak",
        "temporary_spike",
        "persistent_elevated",
    ]
    v01 = detect_dominated_and_duplicate_scenarios(scenarios)
    assert "base" in v01["dominated"]

    with pytest.raises(ValueError, match="Invalid concentration"):
        generate_uncertainty_scenarios([100.0, -5.0])

    with pytest.raises(ValueError, match="unequal coverage"):
        detect_dominated_and_duplicate_scenarios(
            [
                {"scenario_name": "a", "concentrations": [100.0, None]},
                {"scenario_name": "b", "concentrations": [120.0, 130.0]},
            ]
        )
