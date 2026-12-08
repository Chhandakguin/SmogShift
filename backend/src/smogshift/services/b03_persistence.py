"""Persistence service for all nine B03 domain entities using actual validated inputs (no hardcoded metadata)."""

import json
from typing import Any

from sqlalchemy.orm import Session

from smogshift.database.models import (
    EnvironmentReading,
    ForecastSnapshot,
    PollutionScenario,
    RegulatoryActivation,
    RegulatoryDocument,
    RegulatoryRule,
    ScenarioConcentration,
    ScenarioSet,
    TaskEligibilityDecision,
)


def persist_b03_ingestion(
    session: Session,
    *,
    organization_id: str,
    forecast_record: dict[str, Any],
    slots: list[dict[str, Any]],
    site_id: str,
    zone_id: str,
    scenario_set_record: dict[str, Any],
    scenarios: list[dict[str, Any]],
    reg_document_record: dict[str, Any],
    reg_rules: list[dict[str, Any]],
    reg_activations: list[dict[str, Any]],
    eligibility_decisions: list[dict[str, Any]],
) -> None:
    """Persist all nine B03 ORM entities from actual validated inputs in a single transaction."""
    # Candidate ingestion cannot confer human review or activate a legal order.
    if reg_document_record.get("verification_status") != "pending":
        raise ValueError("Regulatory verification requires explicit persisted reviewed evidence")
    if any(a.get("status") != "pending" for a in reg_activations):
        raise ValueError("Regulatory activation requires explicit persisted reviewed evidence")
    if eligibility_decisions:
        raise ValueError("Eligibility decisions must be derived from persisted reviewed evidence")
    with session.begin_nested():
        _persist_candidates(
            session, organization_id=organization_id, forecast_record=forecast_record,
            slots=slots, site_id=site_id, zone_id=zone_id,
            scenario_set_record=scenario_set_record, scenarios=scenarios,
            reg_document_record=reg_document_record, reg_rules=reg_rules,
            reg_activations=reg_activations, eligibility_decisions=eligibility_decisions)
    session.commit()


def _persist_candidates(session, *, organization_id, forecast_record, slots, site_id, zone_id,
                        scenario_set_record, scenarios, reg_document_record, reg_rules,
                        reg_activations, eligibility_decisions):
    fs = ForecastSnapshot(
        forecast_id=forecast_record["forecast_id"],
        provider=forecast_record["provider"],
        model_name=forecast_record["model_name"],
        requested_lat=forecast_record["requested_lat"],
        requested_lon=forecast_record["requested_lon"],
        returned_lat=forecast_record.get("returned_lat"),
        returned_lon=forecast_record.get("returned_lon"),
        fetched_at=forecast_record["fetched_at"],
        model_run_at=forecast_record["model_run_at"],
        native_resolution_km=forecast_record["native_resolution_km"],
        native_interval_minutes=forecast_record["native_interval_minutes"],
        response_interval_minutes=forecast_record["response_interval_minutes"],
        raw_payload_hash=forecast_record["raw_payload_hash"],
        source_url=forecast_record["source_url"],
    )
    session.add(fs)
    session.flush()

    for s in slots:
        session.add(
            EnvironmentReading(
                reading_id=f"{fs.forecast_id}_r_{s['slot_index']}",
                organization_id=organization_id,
                forecast_id=fs.forecast_id,
                site_id=site_id,
                zone_id=zone_id,
                valid_from=s["valid_from"],
                valid_until=s["valid_until"],
                pollutant="PM2.5",
                concentration=s["concentration"],
                unit="ug/m3",
                source_type="forecast",
                quality_status=s["quality_status"],
                coverage_scope="site",
                provenance_reference=fs.source_url,
            )
        )

    ss = ScenarioSet(
        scenario_set_id=scenario_set_record["scenario_set_id"],
        base_forecast_id=fs.forecast_id,
        generator_version=scenario_set_record["generator_version"],
        calibration_status=scenario_set_record["calibration_status"],
    )
    session.add(ss)
    session.flush()

    for idx, sc in enumerate(scenarios):
        sc_id = f"{ss.scenario_set_id}_sc_{idx}"
        session.add(
            PollutionScenario(
                scenario_id=sc_id,
                scenario_set_id=ss.scenario_set_id,
                scenario_name=sc["scenario_name"],
                scenario_type=sc.get("scenario_type", scenario_set_record["calibration_status"]),
                shift_minutes=sc.get("shift_minutes", 0),
                is_base=sc["is_base"],
            )
        )
        session.flush()
        for slot_idx, conc in enumerate(sc["concentrations"]):
            session.add(
                ScenarioConcentration(
                    conc_id=f"{sc_id}_c_{slot_idx}",
                    organization_id=organization_id,
                    scenario_id=sc_id,
                    zone_id=zone_id,
                    slot_index=slot_idx,
                    pollutant="PM2.5",
                    concentration=conc,
                    unit="ug/m3",
                    provenance_reference=ss.scenario_set_id,
                )
            )

    doc = RegulatoryDocument(
        document_id=reg_document_record["document_id"],
        authority=reg_document_record["authority"],
        document_title=reg_document_record["document_title"],
        document_number=reg_document_record["document_number"],
        issued_at=reg_document_record["issued_at"],
        effective_from=reg_document_record["effective_from"],
        effective_until=reg_document_record.get("effective_until"),
        jurisdiction_id=reg_document_record["jurisdiction_id"],
        official_url=reg_document_record["official_url"],
        document_hash=reg_document_record["document_hash"],
        retrieved_at=reg_document_record["retrieved_at"],
        verification_status=reg_document_record["verification_status"],
    )
    session.add(doc)
    session.flush()

    for r in reg_rules:
        session.add(
            RegulatoryRule(
                rule_id=r["rule_id"],
                document_id=doc.document_id,
                industry_id=r["industry_id"],
                task_category=r["task_category"],
                effect=r["effect"],
                activation_condition=json.dumps(r.get("activation_condition", {})),
                exception_conditions=json.dumps(r.get("exception_conditions", {})),
                applicable_zone_types=json.dumps(r["applicable_zone_types"]),
                effective_from=r["effective_from"],
                effective_until=r.get("effective_until"),
                citation_location=r["citation_location"],
                rule_version=r["rule_version"],
            )
        )

    for act in reg_activations:
        if doc.verification_status != "verified" and act["status"] == "active":
            raise ValueError("Cannot activate regulatory rule from an unverified document.")
        session.add(
            RegulatoryActivation(
                activation_id=act["activation_id"],
                document_id=doc.document_id,
                jurisdiction_id=act["jurisdiction_id"],
                rule_reference=act["rule_reference"],
                action=act["action"],
                effective_from=act["effective_from"],
                effective_until=act.get("effective_until"),
                status=act["status"],
            )
        )

    for dec in eligibility_decisions:
        session.add(
            TaskEligibilityDecision(
                decision_id=dec["decision_id"],
                organization_id=organization_id,
                task_id=dec["task_id"],
                slot_interval=dec["slot_interval"],
                regulatory_snapshot_ref=doc.document_id,
                status=dec["status"],
                reason=dec["reason"],
                rule_references_json=json.dumps(dec["rule_references"]),
            )
        )


