"""SQLAlchemy 2.0 ORM models for all 30 V5.0/DATABASE.md logical entities + Phase 3-5 extensions."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all SmogShift ORM models."""


# --- 1-4: Industry, Organization, Worksite & Work Zones ---


class IndustryProfile(Base):
    __tablename__ = "industry_profiles"

    industry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    industry_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    task_taxonomy_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    required_hazards_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v5.0")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Organization(Base):
    __tablename__ = "organizations"

    organization_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_name: Mapped[str] = mapped_column(String(255), nullable=False)
    industry_id: Mapped[str] = mapped_column(ForeignKey("industry_profiles.industry_id"), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class Worksite(Base):
    __tablename__ = "worksites"
    __table_args__ = (
        UniqueConstraint("site_id", "organization_id", name="uq_worksites_org"),
    )

    site_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    site_name: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    jurisdiction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    operational_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    regulatory_category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")


class WorkZone(Base):
    __tablename__ = "work_zones"
    __table_args__ = (
        UniqueConstraint("zone_id", "organization_id", name="uq_work_zones_org"),
        ForeignKeyConstraint(["site_id", "organization_id"], ["worksites.site_id", "worksites.organization_id"], name="fk_work_zones_site_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    zone_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    site_id: Mapped[str] = mapped_column(ForeignKey("worksites.site_id", ondelete="CASCADE"), index=True)
    zone_name: Mapped[str] = mapped_column(String(255), nullable=False)
    environment_type: Mapped[str] = mapped_column(String(32), nullable=False)  # outdoor/indoor/sheltered/mobile
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    local_pollution_source: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")  # true/false/unknown
    concentration_data_source: Mapped[str] = mapped_column(String(64), nullable=False, default="forecast")
    protective_control_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    operational_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")


# --- 5-13: Workforce, Skills, Availability, Restrictions, Exposure, Tasks & Baseline ---


class Worker(Base):
    __tablename__ = "workers"
    __table_args__ = (
        UniqueConstraint("worker_id", "organization_id", name="uq_workers_org"),
        ForeignKeyConstraint(["home_site_id", "organization_id"], ["worksites.site_id", "worksites.organization_id"], name="fk_workers_home_site_id_org"),
    )

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    employment_type: Mapped[str] = mapped_column(String(32), nullable=False, default="daily")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    maximum_work_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    duty_policy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    home_site_id: Mapped[str] = mapped_column(ForeignKey("worksites.site_id"), nullable=False)
    record_source: Mapped[str] = mapped_column(String(32), nullable=False, default="imported")


class WorkerSkill(Base):
    __tablename__ = "worker_skills"
    __table_args__ = (
        UniqueConstraint("skill_id", "organization_id", name="uq_worker_skills_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_skills_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    skill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    skill_code: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    verification_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)


class WorkerAvailability(Base):
    __tablename__ = "worker_availability"
    __table_args__ = (
        UniqueConstraint("availability_id", "organization_id", name="uq_worker_availability_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_availability_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    availability_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    available_from: Mapped[str] = mapped_column(String(32), nullable=False)
    available_until: Mapped[str] = mapped_column(String(32), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(32), nullable=False, default="available")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="imported")


class WorkerDutyRestriction(Base):
    __tablename__ = "worker_duty_restrictions"
    __table_args__ = (
        UniqueConstraint("restriction_id", "organization_id", name="uq_worker_duty_restrictions_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_duty_restrictions_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    restriction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    restriction_type: Mapped[str] = mapped_column(String(64), nullable=False)
    prohibited_zone_types_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    valid_from: Mapped[str] = mapped_column(String(32), nullable=False)
    valid_until: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    authorization_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)


class WorkerExposureHistory(Base):
    __tablename__ = "worker_exposure_history"
    __table_args__ = (
        UniqueConstraint("history_id", "organization_id", name="uq_worker_exposure_history_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_exposure_history_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    history_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    exposure_date: Mapped[str] = mapped_column(String(16), nullable=False)
    exposure_proxy: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None => H33 cold-start
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="ug_h_per_m3")
    coverage_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="modelled")
    methodology_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v5.0")
    assignment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completeness_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("task_id", "organization_id", name="uq_tasks_org"),
        ForeignKeyConstraint(["site_id", "organization_id"], ["worksites.site_id", "worksites.organization_id"], name="fk_tasks_site_id_org"),
        ForeignKeyConstraint(["zone_id", "organization_id"], ["work_zones.zone_id", "work_zones.organization_id"], name="fk_tasks_zone_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    site_id: Mapped[str] = mapped_column(ForeignKey("worksites.site_id", ondelete="CASCADE"), index=True)
    zone_id: Mapped[str] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=False)
    task_name: Mapped[str] = mapped_column(String(255), nullable=False)
    task_category: Mapped[str] = mapped_column(String(64), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    required_workers: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    earliest_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_finish: Mapped[int] = mapped_column(Integer, nullable=False, default=47)
    splittable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    min_segment_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    alternative_paid_work: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    hazard_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    scheduled_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    original_demand_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)


class TaskSkillRequirement(Base):
    __tablename__ = "task_skill_requirements"
    __table_args__ = (
        UniqueConstraint("req_id", "organization_id", name="uq_task_skill_requirements_org"),
        ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_task_skill_requirements_task_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    req_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), index=True)
    required_skill: Mapped[str] = mapped_column(String(64), nullable=False)
    required_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    qualification_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="individual")


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint("dep_id", "organization_id", name="uq_task_dependencies_org"),
        ForeignKeyConstraint(["predecessor_task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_task_dependencies_predecessor_task_id_org"),
        ForeignKeyConstraint(["successor_task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_task_dependencies_successor_task_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    dep_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    predecessor_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), index=True)
    successor_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), index=True)
    dependency_type: Mapped[str] = mapped_column(String(32), nullable=False, default="finish_to_start")
    minimum_lag_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BaselineAssignment(Base):
    __tablename__ = "baseline_assignments"
    __table_args__ = (
        UniqueConstraint("assignment_ref", "organization_id", name="uq_baseline_assignments_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_baseline_assignments_worker_id_org"),
        ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_baseline_assignments_task_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    assignment_ref: Mapped[str] = mapped_column(String(64), primary_key=True)
    baseline_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), nullable=False)
    start_at: Mapped[str] = mapped_column(String(32), nullable=False)
    end_at: Mapped[str] = mapped_column(String(32), nullable=False)
    assignment_status: Mapped[str] = mapped_column(String(32), nullable=False, default="planned")


# --- 14-18: Environmental Forecasts & Scenarios ---


class ForecastSnapshot(Base):
    __tablename__ = "forecast_snapshots"

    forecast_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_lat: Mapped[float] = mapped_column(Float, nullable=False)
    requested_lon: Mapped[float] = mapped_column(Float, nullable=False)
    returned_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    returned_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    model_run_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    native_resolution_km: Mapped[float] = mapped_column(Float, nullable=False)
    native_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    response_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)


class EnvironmentReading(Base):
    __tablename__ = "environment_readings"
    __table_args__ = (
        UniqueConstraint("reading_id", "organization_id", name="uq_environment_readings_org"),
        ForeignKeyConstraint(["site_id", "organization_id"], ["worksites.site_id", "worksites.organization_id"], name="fk_environment_readings_site_id_org"),
        ForeignKeyConstraint(["zone_id", "organization_id"], ["work_zones.zone_id", "work_zones.organization_id"], name="fk_environment_readings_zone_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    reading_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    forecast_id: Mapped[str | None] = mapped_column(ForeignKey("forecast_snapshots.forecast_id"), nullable=True)
    site_id: Mapped[str] = mapped_column(ForeignKey("worksites.site_id", ondelete="CASCADE"), index=True)
    zone_id: Mapped[str | None] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=True)
    valid_from: Mapped[str] = mapped_column(String(32), nullable=False)
    valid_until: Mapped[str] = mapped_column(String(32), nullable=False)
    pollutant: Mapped[str] = mapped_column(String(16), nullable=False, default="PM2.5")
    concentration: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="ug/m3")
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # forecast/measured/assumed
    quality_status: Mapped[str] = mapped_column(String(32), nullable=False)  # valid/stale/missing/invalid
    coverage_scope: Mapped[str] = mapped_column(String(32), nullable=False)  # regional/site/zone
    provenance_reference: Mapped[str] = mapped_column(String(255), nullable=False)


class ScenarioSet(Base):
    __tablename__ = "scenario_sets"

    scenario_set_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    base_forecast_id: Mapped[str] = mapped_column(ForeignKey("forecast_snapshots.forecast_id"), nullable=False)
    generator_version: Mapped[str] = mapped_column(String(32), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    calibration_status: Mapped[str] = mapped_column(String(32), nullable=False, default="illustrative")
    scenario_parameters_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class PollutionScenario(Base):
    __tablename__ = "pollution_scenarios"

    scenario_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scenario_set_id: Mapped[str] = mapped_column(ForeignKey("scenario_sets.scenario_set_id", ondelete="CASCADE"), index=True)
    scenario_name: Mapped[str] = mapped_column(String(64), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(64), nullable=False)
    shift_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_base: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ScenarioConcentration(Base):
    __tablename__ = "scenario_concentrations"
    __table_args__ = (
        UniqueConstraint("conc_id", "organization_id", name="uq_scenario_concentrations_org"),
        ForeignKeyConstraint(["zone_id", "organization_id"], ["work_zones.zone_id", "work_zones.organization_id"], name="fk_scenario_concentrations_zone_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    conc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scenario_id: Mapped[str] = mapped_column(ForeignKey("pollution_scenarios.scenario_id", ondelete="CASCADE"), index=True)
    zone_id: Mapped[str] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    pollutant: Mapped[str] = mapped_column(String(16), nullable=False, default="PM2.5")
    concentration: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="ug/m3")
    provenance_reference: Mapped[str] = mapped_column(String(255), nullable=False)


# --- 19-22: Regulatory Documents & Eligibility ---


class RegulatoryDocument(Base):
    __tablename__ = "regulatory_documents"

    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    authority: Mapped[str] = mapped_column(String(128), nullable=False)
    document_title: Mapped[str] = mapped_column(String(255), nullable=False)
    document_number: Mapped[str] = mapped_column(String(64), nullable=False)
    issued_at: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_from: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_until: Mapped[str | None] = mapped_column(String(32), nullable=True)
    jurisdiction_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    official_url: Mapped[str] = mapped_column(String(512), nullable=False)
    document_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")


class RegulatoryRule(Base):
    __tablename__ = "regulatory_rules"

    rule_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("regulatory_documents.document_id", ondelete="CASCADE"), index=True)
    industry_id: Mapped[str] = mapped_column(ForeignKey("industry_profiles.industry_id"), nullable=False)
    task_category: Mapped[str] = mapped_column(String(64), nullable=False)
    effect: Mapped[str] = mapped_column(String(32), nullable=False)  # prohibit/conditionally_allow/review
    activation_condition: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    applicable_zone_types: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    exception_conditions: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    effective_from: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_until: Mapped[str | None] = mapped_column(String(32), nullable=True)
    citation_location: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)


class RegulatoryActivation(Base):
    __tablename__ = "regulatory_activations"

    activation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("regulatory_documents.document_id", ondelete="CASCADE"), index=True)
    jurisdiction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # activate/revoke/extend
    effective_from: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_until: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")


class TaskEligibilityDecision(Base):
    __tablename__ = "task_eligibility_decisions"
    __table_args__ = (
        UniqueConstraint("decision_id", "organization_id", name="uq_task_eligibility_decisions_org"),
        ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_task_eligibility_decisions_task_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), index=True)
    slot_interval: Mapped[str] = mapped_column(String(64), nullable=False)
    regulatory_snapshot_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # eligible/prohibited/review
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    rule_references_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")


# --- 23-25: Wages, Projections & Disruption Ledger ---


class WorkerPayTerm(Base):
    __tablename__ = "worker_pay_terms"
    __table_args__ = (
        CheckConstraint(
            "(rate_paise IS NULL OR (typeof(rate_paise) = 'integer' AND rate_paise >= 0)) AND "
            "(normal_paid_minutes IS NULL OR (typeof(normal_paid_minutes) = 'integer' AND normal_paid_minutes >= "
            "0)) AND (guaranteed_pay_paise IS NULL OR (typeof(guaranteed_pay_paise) = 'integer' AND "
            "guaranteed_pay_paise >= 0))",
            name="ck_term_amounts",
        ),
        CheckConstraint(
            "verification_status <> 'verified' OR (coalesce(length(trim(verification_reference)), 0) > 0 AND "
            "pay_type IN ('daily','hourly','salaried','piece','other') AND rate_paise IS NOT NULL AND "
            "guaranteed_pay_paise IS NOT NULL AND normal_paid_minutes > 0 AND normal_paid_minutes IS NOT NULL AND "
            "coalesce(length(trim(paid_break_policy)), 0) > 0 AND coalesce(length(trim(partial_day_policy)), 0) > "
            "0)",
            name="ck_term_verified",
        ),
        UniqueConstraint("pay_terms_id", "organization_id", name="uq_worker_pay_terms_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_pay_terms_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    pay_terms_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    verification_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pay_type: Mapped[str] = mapped_column(String(32), nullable=False)  # daily/hourly/salaried/piece
    rate_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normal_paid_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    guaranteed_pay_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paid_break_policy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    partial_day_policy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    effective_from: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_until: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")


class WageProjectionRecord(Base):
    __tablename__ = "wage_projections"
    __table_args__ = (
        CheckConstraint(
            "typeof(expected_pay_paise) = 'integer' AND expected_pay_paise >= 0 AND typeof(owed_pay_paise) = "
            "'integer' AND owed_pay_paise >= 0 AND typeof(projected_retained_pay_paise) = 'integer' AND "
            "projected_retained_pay_paise >= 0 AND typeof(potential_income_gap_paise) = 'integer' AND "
            "potential_income_gap_paise >= 0",
            name="ck_projection_amounts",
        ),
        CheckConstraint(
            "projected_retained_pay_paise >= owed_pay_paise AND potential_income_gap_paise = max(0, "
            "expected_pay_paise - projected_retained_pay_paise)",
            name="ck_projection_h23_d106",
        ),
        UniqueConstraint("plan_id", "worker_id", name="uq_projection_plan_worker"),
        UniqueConstraint("wage_proj_id", "organization_id", name="uq_wage_projections_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_wage_projections_plan_id_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_wage_projections_worker_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    wage_proj_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id"), nullable=False)
    expected_pay_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    owed_pay_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    projected_retained_pay_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    potential_income_gap_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    # D106 per-worker cap in paise and individual loss in basis points (undefined at zero baseline).
    capped_baseline_preserved_paise: Mapped[int] = mapped_column(Integer, Computed("min(expected_pay_paise, projected_retained_pay_paise)"))
    loss_ratio_bps: Mapped[float | None] = mapped_column(Float, Computed("CASE WHEN expected_pay_paise > 0 THEN (10000.0 * potential_income_gap_paise) / expected_pay_paise END"))
    calculation_version: Mapped[str] = mapped_column(String(32), nullable=False, default="d106_v5.0")
    assumptions_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class DisruptionLedger(Base):
    __tablename__ = "disruption_ledger"
    __table_args__ = (
        CheckConstraint(
            "estimated_income_gap_paise IS NULL OR (typeof(estimated_income_gap_paise) = 'integer' AND "
            "estimated_income_gap_paise >= 0)",
            name="ck_ledger_gap",
        ),
        UniqueConstraint("event_id", "organization_id", name="uq_disruption_ledger_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_disruption_ledger_worker_id_org"),
        ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_disruption_ledger_task_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id"), nullable=False)
    original_assignment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    disruption_start: Mapped[str] = mapped_column(String(32), nullable=False)
    disruption_end: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    regulatory_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    alternative_assignment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual_lost_work_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_income_gap_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    realized_income_gap_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_evidence_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_evidence_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_status: Mapped[str] = mapped_column(String(32), nullable=False, default="projected")


# --- 26-30: Optimization Runs, Candidate Plans, Assignments, Metrics & Approvals ---


class OptimizationRun(Base):
    __tablename__ = "optimization_runs"
    __table_args__ = (
        UniqueConstraint("run_id", "organization_id", name="uq_optimization_runs_org"),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    planning_start: Mapped[str] = mapped_column(String(32), nullable=False)
    planning_end: Mapped[str] = mapped_column(String(32), nullable=False)
    slot_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="robust")
    forecast_snapshot_id: Mapped[str] = mapped_column(ForeignKey("forecast_snapshots.forecast_id"), nullable=False)
    scenario_set_id: Mapped[str] = mapped_column(ForeignKey("scenario_sets.scenario_set_id"), nullable=False)
    regulatory_snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v5.0")
    input_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    solver_version: Mapped[str] = mapped_column(String(32), nullable=False)
    random_seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    time_limit_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    run_status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CandidatePlan(Base):
    __tablename__ = "candidate_plans"
    __table_args__ = (
        UniqueConstraint("plan_id", "organization_id", name="uq_candidate_plans_org"),
        ForeignKeyConstraint(["run_id", "organization_id"], ["optimization_runs.run_id", "optimization_runs.organization_id"], name="fk_candidate_plans_run_id_org"),
        CheckConstraint("target_b_paise >= 0 AND target_u_slots >= 0 AND target_t_score >= 0", name="ck_candidate_targets"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    plan_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("optimization_runs.run_id", ondelete="CASCADE"), index=True)
    # D106: capped preserved paise, legitimate 30-minute work slots, priority score.
    target_b_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    target_u_slots: Mapped[int] = mapped_column(Integer, nullable=False)
    target_t_score: Mapped[int] = mapped_column(Integer, nullable=False)
    total_exposure_base: Mapped[int] = mapped_column(Integer, nullable=False)
    total_exposure_worst: Mapped[int] = mapped_column(Integer, nullable=False)
    maximum_worker_exposure: Mapped[int] = mapped_column(Integer, nullable=False)
    projected_retained_pay: Mapped[int] = mapped_column(Integer, nullable=False)
    priority_weighted_completion: Mapped[int] = mapped_column(Integer, nullable=False)
    schedule_change_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    solver_status: Mapped[str] = mapped_column(String(32), nullable=False)
    objective_bound: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pareto_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    recommendation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")


class PlanAssignment(Base):
    __tablename__ = "plan_assignments"
    __table_args__ = (
        UniqueConstraint("assignment_id", "organization_id", name="uq_plan_assignments_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_plan_assignments_plan_id_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_plan_assignments_worker_id_org"),
        ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.task_id", "tasks.organization_id"], name="fk_plan_assignments_task_id_org"),
        ForeignKeyConstraint(["zone_id", "organization_id"], ["work_zones.zone_id", "work_zones.organization_id"], name="fk_plan_assignments_zone_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    assignment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.task_id"), nullable=True)
    zone_id: Mapped[str] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=False)
    start_at: Mapped[str] = mapped_column(String(32), nullable=False)
    end_at: Mapped[str] = mapped_column(String(32), nullable=False)
    paid_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    assignment_type: Mapped[str] = mapped_column(String(32), nullable=False)  # work/rest/approved_other


class PlanScenarioMetric(Base):
    __tablename__ = "plan_scenario_metrics"
    __table_args__ = (
        UniqueConstraint("metric_id", "organization_id", name="uq_plan_scenario_metrics_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_plan_scenario_metrics_plan_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    metric_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    scenario_id: Mapped[str] = mapped_column(ForeignKey("pollution_scenarios.scenario_id"), nullable=False)
    total_exposure: Mapped[int] = mapped_column(Integer, nullable=False)
    max_worker_exposure: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_exposures_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class PlanApproval(Base):
    __tablename__ = "plan_approvals"
    __table_args__ = (
        UniqueConstraint("approval_id", "organization_id", name="uq_plan_approvals_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_plan_approvals_plan_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v5.0")


# --- Phase 3-5 Extensions & Immutable Snapshots ---


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (
        CheckConstraint(
            "validation_status = 'draft' OR (validation_status = 'validated' AND schema_version = 'v5.0' AND "
            "length(content_sha256) = 64 AND json_valid(canonical_payload_json) AND "
            "coalesce(json_extract(canonical_payload_json, '$.organization_id') = organization_id, 0))",
            name="ck_snapshot_status",
        ),
        UniqueConstraint("snapshot_id", "organization_id", name="uq_snapshots_org"),
    )

    snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v5.0")
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class WorkerSlotState(Base):
    __tablename__ = "worker_slot_states"
    __table_args__ = (
        UniqueConstraint("plan_id", "worker_id", "slot_index", name="uq_plan_worker_slot"),
        UniqueConstraint("slot_state_id", "organization_id", name="uq_worker_slot_states_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_worker_slot_states_plan_id_org"),
        ForeignKeyConstraint(["worker_id", "organization_id"], ["workers.worker_id", "workers.organization_id"], name="fk_worker_slot_states_worker_id_org"),
        ForeignKeyConstraint(["location_zone_id", "organization_id"], ["work_zones.zone_id", "work_zones.organization_id"], name="fk_worker_slot_states_location_zone_id_org"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    slot_state_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id"), nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    activity_state: Mapped[str] = mapped_column(String(32), nullable=False)
    location_zone_id: Mapped[str | None] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=True)


class SolverStageResult(Base):
    __tablename__ = "solver_stage_results"
    __table_args__ = (
        UniqueConstraint("plan_id", "stage_index", name="uq_plan_stage"),
        UniqueConstraint("stage_result_id", "organization_id", name="uq_solver_stage_results_org"),
        ForeignKeyConstraint(["plan_id", "organization_id"], ["candidate_plans.plan_id", "candidate_plans.organization_id"], name="fk_solver_stage_results_plan_id_org"),
        CheckConstraint("stage_index >= 0 AND elapsed_ms >= 0", name="ck_stage_nonnegative"),
        CheckConstraint("solver_status IN ('OPTIMAL','FEASIBLE','INFEASIBLE','UNKNOWN','MODEL_INVALID','SKIPPED')", name="ck_stage_status"),
        CheckConstraint("direction IS NULL OR direction IN ('min','max')", name="ck_stage_direction"),
    )
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False, index=True)

    stage_result_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("candidate_plans.plan_id", ondelete="CASCADE"), index=True)
    stage_index: Mapped[int] = mapped_column(Integer, nullable=False)
    solver_status: Mapped[str] = mapped_column(String(32), nullable=False)
    objective_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proven_bound: Mapped[float | None] = mapped_column(Float, nullable=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL means historical metadata was not captured; never infer a stage name or proof.
    stage_name: Mapped[str | None] = mapped_column(String(32), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(3), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)


class SolverRunBinding(Base):
    __tablename__ = "solver_run_bindings"
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "organization_id"], ["optimization_runs.run_id", "optimization_runs.organization_id"], name="fk_solver_binding_run_org"),
        CheckConstraint("json_valid(request_json) AND json_valid(source_json) AND json_valid(evidence_json)", name="ck_solver_binding_json"),
    )
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    engine_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ortools_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    persisted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


@event.listens_for(Snapshot, "before_update")
def _prevent_snapshot_update(_mapper, _connection, _target) -> None:
    raise ValueError("Snapshots are immutable and cannot be updated.")


@event.listens_for(Snapshot, "before_delete")
def _prevent_snapshot_delete(_mapper, _connection, _target) -> None:
    raise ValueError("Snapshots are immutable and cannot be deleted.")

# B03 explicit reviewed evidence and append-only operational source bindings.
class RegulatoryReview(Base):
    __tablename__ = "regulatory_reviews"
    review_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False)
    site_id: Mapped[str] = mapped_column(ForeignKey("worksites.site_id"), nullable=False)
    jurisdiction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_from: Mapped[str] = mapped_column(String(32), nullable=False)
    valid_until: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_version: Mapped[str] = mapped_column(String(64), nullable=False)


class RegulatoryChange(Base):
    __tablename__ = "regulatory_changes"
    change_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    jurisdiction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("regulatory_documents.document_id"), nullable=False)
    affected_document_id: Mapped[str] = mapped_column(ForeignKey("regulatory_documents.document_id"), nullable=False)
    relationship: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (CheckConstraint("relationship IN ('supersedes','revokes')", name="ck_reg_change_kind"),)


class OperationalBinding(Base):
    __tablename__ = "operational_bindings"
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("snapshots.snapshot_id"), primary_key=True)
    review_id: Mapped[str] = mapped_column(ForeignKey("regulatory_reviews.review_id"), nullable=False)
    scenario_set_id: Mapped[str] = mapped_column(ForeignKey("scenario_sets.scenario_set_id"), nullable=False)
    source_version: Mapped[str] = mapped_column(String(64), nullable=False)


for immutable_model in (RegulatoryReview, RegulatoryChange, OperationalBinding, SolverRunBinding):
    event.listen(immutable_model, "before_update", _prevent_snapshot_update)
    event.listen(immutable_model, "before_delete", _prevent_snapshot_delete)


class TaskExecution(Base):
    """Verified execution record required before consuming backlog demand (0005)."""

    __tablename__ = "task_executions"
    __table_args__ = (
        ForeignKeyConstraint(["task_id","organization_id"],["tasks.task_id","tasks.organization_id"],name="fk_task_exec_task_org"),
        ForeignKeyConstraint(["worker_id","organization_id"],["workers.worker_id","workers.organization_id"],name="fk_task_exec_worker_org"),
        ForeignKeyConstraint(["plan_id","organization_id"],["candidate_plans.plan_id","candidate_plans.organization_id"],name="fk_task_exec_plan_org"),
    )

    execution_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), index=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("candidate_plans.plan_id"), nullable=True)
    executed_date: Mapped[str] = mapped_column(String(16), nullable=False)
    executed_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class WorkerSlotExecution(Base):
    """Realized worker-slot execution history for future-only reoptimization (0005)."""

    __tablename__ = "worker_slot_executions"
    __table_args__ = (
        UniqueConstraint("organization_id", "worker_id", "executed_date", "slot_index", name="uq_exec_worker_date_slot"),
        ForeignKeyConstraint(["worker_id","organization_id"],["workers.worker_id","workers.organization_id"],name="fk_slot_exec_worker_org"),
        ForeignKeyConstraint(["task_id","organization_id"],["tasks.task_id","tasks.organization_id"],name="fk_slot_exec_task_org"),
        ForeignKeyConstraint(["plan_id","organization_id"],["candidate_plans.plan_id","candidate_plans.organization_id"],name="fk_slot_exec_plan_org"),
        ForeignKeyConstraint(["location_zone_id","organization_id"],["work_zones.zone_id","work_zones.organization_id"],name="fk_slot_exec_zone_org"),
    )

    slot_exec_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.worker_id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("candidate_plans.plan_id"), nullable=True)
    executed_date: Mapped[str] = mapped_column(String(16), nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    activity_state: Mapped[str] = mapped_column(String(32), nullable=False)
    location_zone_id: Mapped[str | None] = mapped_column(ForeignKey("work_zones.zone_id"), nullable=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.task_id"), nullable=True)
    realized_exposure_scaled: Mapped[int] = mapped_column(Integer, nullable=False)
    earned_pay_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class MonitoringJob(Base):
    """Durable monitoring job queue for org-scoped deduplication and recovery (0005)."""

    __tablename__ = "monitoring_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "event_id", name="uq_monitor_org_event"),
        CheckConstraint("source_event_id IS NULL OR source_event_id=event_id",name="ck_monitor_event_binding"),
        ForeignKeyConstraint(["source_event_id","organization_id"],["monitoring_sources.event_id","monitoring_sources.organization_id"],name="fk_monitor_source_org"),
        ForeignKeyConstraint(["result_run_id","organization_id"],["optimization_runs.run_id","optimization_runs.organization_id"],name="fk_monitor_result_org"),
    )
    source_event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id", ondelete="CASCADE"), index=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    queued_follow_up_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class ExecutionReview(Base):
    __tablename__ = "execution_reviews"
    __table_args__ = (
        UniqueConstraint("evidence_id","organization_id",name="uq_execution_review_org"),
        CheckConstraint("json_valid(request_json) AND json_valid(prefix_json) AND json_valid(records_json)",name="ck_execution_review_json"),
    )
    evidence_id: Mapped[str] = mapped_column(String(64),primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"),nullable=False)
    request_json: Mapped[str] = mapped_column(Text,nullable=False)
    prefix_json: Mapped[str] = mapped_column(Text,nullable=False)
    records_json: Mapped[str] = mapped_column(Text,nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(128),nullable=False)
    evidence_reference: Mapped[str] = mapped_column(Text,nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False)


class InterventionAuthorization(Base):
    __tablename__ = "intervention_authorizations"
    __table_args__ = (
        ForeignKeyConstraint(["worker_id","organization_id"],["workers.worker_id","workers.organization_id"],name="fk_intervention_worker_org"),
        ForeignKeyConstraint(["task_id","organization_id"],["tasks.task_id","tasks.organization_id"],name="fk_intervention_task_org"),
        CheckConstraint("kind IN ('suspension_floor','suspension_additive','backlog_release')",name="ck_intervention_kind"),
        CheckConstraint("(kind='backlog_release' AND task_id IS NOT NULL AND worker_id IS NULL AND amount_paise IS NULL) OR (kind!='backlog_release' AND worker_id IS NOT NULL AND task_id IS NULL AND typeof(amount_paise)='integer' AND amount_paise>=0)",name="ck_intervention_scope"),
    )
    authorization_id: Mapped[str] = mapped_column(String(64),primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"),nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(64),nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(64),nullable=True)
    kind: Mapped[str] = mapped_column(String(32),nullable=False)
    amount_paise: Mapped[int | None] = mapped_column(Integer,nullable=True)
    valid_from: Mapped[str] = mapped_column(String(32),nullable=False)
    valid_until: Mapped[str] = mapped_column(String(32),nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(128),nullable=False)
    evidence_reference: Mapped[str] = mapped_column(Text,nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False)


class MonitoringSource(Base):
    __tablename__ = "monitoring_sources"
    __table_args__ = (
        ForeignKeyConstraint(["run_id","organization_id"],["optimization_runs.run_id","optimization_runs.organization_id"],name="fk_monitor_source_run_org"),
        ForeignKeyConstraint(["execution_evidence_id","organization_id"],["execution_reviews.evidence_id","execution_reviews.organization_id"],name="fk_monitor_execution_org"),
        CheckConstraint("json_valid(request_json) AND json_valid(target_json) AND json_valid(source_json)",name="ck_monitor_source_json"),
    )
    event_id: Mapped[str] = mapped_column(String(64),primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"),primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64),nullable=False)
    execution_evidence_id: Mapped[str | None] = mapped_column(String(64),nullable=True)
    forecast_id: Mapped[str] = mapped_column(ForeignKey("forecast_snapshots.forecast_id"),nullable=False)
    document_id: Mapped[str] = mapped_column(ForeignKey("regulatory_documents.document_id"),nullable=False)
    request_json: Mapped[str] = mapped_column(Text,nullable=False)
    target_json: Mapped[str] = mapped_column(Text,nullable=False)
    source_json: Mapped[str] = mapped_column(Text,nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=_utc_now)


from sqlalchemy import Index, text as sql_text
Index("uq_monitor_running_org",MonitoringJob.organization_id,unique=True,
      sqlite_where=sql_text("status='running' AND lease_token IS NOT NULL"))
for immutable_model in (ExecutionReview,InterventionAuthorization,MonitoringSource):
    event.listen(immutable_model,"before_update",_prevent_snapshot_update)
    event.listen(immutable_model,"before_delete",_prevent_snapshot_delete)


# IMP-023: authentication and API lifecycle are distinct from solver/monitor statuses.
class ApiCredential(Base):
    __tablename__ = "api_credentials"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False)
    roles_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (CheckConstraint("length(token_hash)=64 AND json_valid(roles_json)",name="ck_api_credential"),)


class ApiSnapshotBinding(Base):
    __tablename__ = "api_snapshot_bindings"
    snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scenario_set_id: Mapped[str] = mapped_column(ForeignKey("scenario_sets.scenario_set_id"), nullable=False)
    parent_snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intervention_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hypothetical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (
        ForeignKeyConstraint(["snapshot_id","organization_id"],["snapshots.snapshot_id","snapshots.organization_id"],name="fk_api_snapshot_org"),
        ForeignKeyConstraint(["parent_snapshot_id","organization_id"],["snapshots.snapshot_id","snapshots.organization_id"],name="fk_api_snapshot_parent_org"),
        CheckConstraint("json_valid(request_json) AND length(request_hash)=64",name="ck_api_snapshot_request"),
    )


class ApiJob(Base):
    __tablename__ = "api_jobs"
    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.organization_id"), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    __table_args__ = (
        UniqueConstraint("organization_id","operation","idempotency_key",name="uq_api_job_idempotency"),
        ForeignKeyConstraint(["snapshot_id","organization_id"],["snapshots.snapshot_id","snapshots.organization_id"],name="fk_api_job_snapshot_org"),
        ForeignKeyConstraint(["result_run_id","organization_id"],["optimization_runs.run_id","optimization_runs.organization_id"],name="fk_api_job_result_org"),
        CheckConstraint("status IN ('queued','running','completed','partial','failed','cancelled')",name="ck_api_job_status"),
        CheckConstraint("json_valid(payload_json) AND json_valid(result_json)",name="ck_api_job_json"),
    )


class ApiAuditEvent(Base):
    __tablename__ = "api_audit_events"
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.organization_id"), nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    versions_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    __table_args__ = (CheckConstraint("json_valid(versions_json)",name="ck_api_audit_versions"),)


for immutable_model in (ApiSnapshotBinding, ApiAuditEvent):
    event.listen(immutable_model,"before_update",_prevent_snapshot_update)
    event.listen(immutable_model,"before_delete",_prevent_snapshot_delete)
