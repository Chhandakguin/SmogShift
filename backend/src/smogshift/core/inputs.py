"""Validated, versioned scheduling data at the B02/B03 boundary."""
from datetime import datetime, time, timezone
from graphlib import TopologicalSorter, CycleError
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_INT = 2**63 - 1
Count = Annotated[int, Field(ge=0, le=MAX_INT)]
Positive = Annotated[int, Field(gt=0, le=MAX_INT)]
Id = Annotated[str, Field(min_length=1, pattern=r"^\S(?:.*\S)?$")]
INDUSTRIES = ("Construction", "Agriculture", "Delivery", "Municipal services", "Security", "Industrial operations")


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class WorkerInput(Record):
    worker_id: Id
    display_name: Id
    # Only qualifications verified by the referenced source belong in skills.
    qualification_reference: Id
    skills: list[Id]
    available_from: str
    available_until: str
    hourly_rate_paise: Count | None
    baseline_pay_paise: Count | None
    guaranteed_pay_paise: Count | None
    pay_type: Literal["hourly", "daily", "salaried", "piece", "unknown"]
    pay_terms_reference: Id | None
    rate_paise: Count | None
    paid_break_policy: Id | None
    partial_day_policy: Id | None
    pay_rounding: Id | None
    home_zone_id: Id
    maximum_continuous_slots: Positive
    minimum_break_slots: Count
    maximum_work_minutes: Positive
    prohibited_zones: list[Id]
    # Comparable previous seven calendar days, in µg·h/m³. None preserves missing history.
    history_ug_h_m3: Annotated[list[Annotated[float, Field(ge=0)] | None], Field(min_length=7, max_length=7)]


class TaskInput(Record):
    task_id: Id
    task_name: Id
    zone_type: Literal["indoor", "outdoor", "sheltered", "mobile"]
    zone_id: Id
    required_skill: Id
    duration_minutes: Positive
    required_workers: Positive
    priority: Positive
    earliest_slot: Count
    end_slot: Positive
    eligibility: list[Literal["eligible", "prohibited", "review"]]
    resource_demand: dict[Id, Positive]
    alternative_paid_work: bool
    backlog_ready: bool
    essential: bool
    fixed_crew: bool
    splittable: bool
    minimum_segment_slots: Positive
    role_requirements: dict[Id, Positive]


class Dependency(Record):
    predecessor_task_id: Id
    successor_task_id: Id
    lag_slots: Count


class BaselineAssignmentInput(Record):
    worker_id: Id
    task_id: Id
    start_slot: Count
    end_slot: Positive


class ScenarioInput(Record):
    scenario_name: Id
    is_base: bool
    calibration_status: Literal["illustrative", "empirical"]
    source_reference: Id
    # Rows follow slot order and use PM2.5 µg/m³, with integer scaling x10.
    pm25_tenths_ug_m3: dict[Id, list[Count]]


class ZoneInput(Record):
    zone_id: Id
    zone_type: Literal["indoor", "outdoor", "sheltered", "mobile"]
    capacity: Positive


def indexed(rows, key):
    result = {getattr(row, key): row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"Duplicate {key}")
    return result


class OptimizationInput(Record):
    schema_version: Literal["v5.0"]
    policy_version: Id
    regulatory_reference: Id
    forecast_reference: Id
    scenario_set_version: Id
    history_methodology: Id
    organization_id: Id
    site_id: Id
    horizon_start: str
    timezone: Id
    provenance: Id
    industry: Id
    industry_id: Id
    fixture_tier: Literal["small_test", "B"] | None
    seed: int | None
    slot_minutes: Literal[30]
    slot_count: Annotated[int, Field(ge=1, le=48)]
    workers: Annotated[list[WorkerInput], Field(min_length=1)]
    tasks: Annotated[list[TaskInput], Field(min_length=1)]
    zones: Annotated[list[ZoneInput], Field(min_length=1)]
    resources: dict[Id, Positive]
    travel_slots: dict[Id, dict[Id, Count]]
    dependencies: list[Dependency]
    baseline_assignments: list[BaselineAssignmentInput]
    scenarios: Annotated[list[ScenarioInput], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_domain(self):
        if self.industry not in INDUSTRIES or self.industry_id != f"IND{INDUSTRIES.index(self.industry) + 1:03}":
            raise ValueError("Industry ID/name mismatch")
        start = datetime.fromisoformat(self.horizon_start)
        if start.tzinfo is None or start.second or start.microsecond:
            raise ValueError("Horizon requires an offset and whole minutes")
        try:
            local = start.astimezone(ZoneInfo(self.timezone))
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone") from exc
        self.horizon_start = start.astimezone(timezone.utc).isoformat()
        first_minute = local.hour * 60 + local.minute
        if first_minute % 30 or first_minute + self.slot_count * 30 > 1440:
            raise ValueError("Horizon must fit the one-day half-hour grid")
        zones = indexed(self.zones, "zone_id")
        workers = indexed(self.workers, "worker_id")
        tasks = indexed(self.tasks, "task_id")
        indexed(self.scenarios, "scenario_name")
        if set(self.travel_slots) != zones.keys():
            raise ValueError("Incomplete travel matrix")
        for origin, destinations in self.travel_slots.items():
            if destinations.keys() != zones.keys() or destinations[origin] != 0:
                raise ValueError("Invalid zone travel matrix")
        maximum_earnings = 0
        for worker in workers.values():
            if worker.home_zone_id not in zones or len(worker.skills) != len(set(worker.skills)):
                raise ValueError("Invalid home zone or duplicate qualification")
            if worker.maximum_work_minutes % 30:
                raise ValueError("Worker maximum work time must be on grid")
            begin, end = (time.fromisoformat(t) for t in (worker.available_from, worker.available_until))
            if begin >= end or any(t.tzinfo or t.second or t.microsecond or t.minute % 30 for t in (begin, end)):
                raise ValueError("Invalid worker availability interval")
            if set(worker.prohibited_zones) - zones.keys():
                raise ValueError("Unknown duty restriction zone")
            if worker.pay_terms_reference is None and any(x is not None for x in
                    (worker.hourly_rate_paise, worker.guaranteed_pay_paise, worker.rate_paise, worker.baseline_pay_paise)):
                raise ValueError("Known pay requires a pay terms reference")
            if worker.pay_type == "unknown" and worker.rate_paise is not None:
                raise ValueError("Unknown pay type cannot specify a rate")
            if worker.rate_paise is not None and not all((worker.paid_break_policy, worker.partial_day_policy, worker.pay_rounding)):
                raise ValueError("Incomplete pay policies")
            if worker.pay_type == "hourly" and worker.hourly_rate_paise != worker.rate_paise:
                raise ValueError("Inconsistent hourly pay")
            if worker.hourly_rate_paise is not None and worker.pay_type != "hourly":
                raise ValueError("Hourly rates require hourly terms")
            if worker.rate_paise is not None and worker.pay_type == "hourly":
                # Half-hour slots pay half the hourly rate; round upward for an overflow bound only.
                hourly_bound = (worker.rate_paise * self.slot_count + 1) // 2
                maximum_earnings += max(hourly_bound, worker.guaranteed_pay_paise or 0)
        if maximum_earnings > MAX_INT or sum(t.priority for t in tasks.values()) > MAX_INT:
            raise ValueError("Pay or task priority aggregate overflow")
        for task in tasks.values():
            if task.zone_id not in zones or zones[task.zone_id].zone_type != task.zone_type:
                raise ValueError("Invalid task zone")
            if not (task.earliest_slot < task.end_slot <= self.slot_count) or task.duration_minutes % 30:
                raise ValueError("Invalid task window or duration grid")
            if task.duration_minutes > (task.end_slot - task.earliest_slot) * self.slot_minutes:
                raise ValueError("Task duration exceeds time window")
            if task.minimum_segment_slots > task.duration_minutes // 30 or sum(task.role_requirements.values()) > task.required_workers:
                raise ValueError("Invalid minimum segment or exclusive-role crew counts")
            if len(task.eligibility) != self.slot_count or task.resource_demand.keys() - self.resources.keys():
                raise ValueError("Missing eligibility or unknown resource")
        graph = TopologicalSorter(dict.fromkeys(tasks, ()))
        edges = set()
        for dep in self.dependencies:
            edge = (dep.predecessor_task_id, dep.successor_task_id)
            if not set(edge) <= tasks.keys() or edge in edges:
                raise ValueError("Unknown or duplicate dependency")
            edges.add(edge)
            graph.add(edge[1], edge[0])
        try:
            graph.prepare()
        except CycleError as exc:
            raise ValueError("Cyclic task dependencies") from exc
        occupied = set()
        for row in self.baseline_assignments:
            if row.worker_id not in workers or row.task_id not in tasks or not row.start_slot < row.end_slot <= self.slot_count:
                raise ValueError("Invalid baseline assignment")
            slots = {(row.worker_id, slot) for slot in range(row.start_slot, row.end_slot)}
            if occupied & slots:
                raise ValueError("Overlapping baseline worker assignments")
            occupied.update(slots)
        if any(s.scenario_name.upper().startswith("HOLDOUT_") for s in self.scenarios):
            raise ValueError("Held-out trajectories cannot be used as optimization inputs")
        if sum(s.is_base for s in self.scenarios) != 1:
            raise ValueError("Exactly one base scenario required")
        for scenario in self.scenarios:
            if scenario.pm25_tenths_ug_m3.keys() != zones.keys():
                raise ValueError("Incomplete scenario zone coverage")
            for values in scenario.pm25_tenths_ug_m3.values():
                if len(values) != self.slot_count:
                    raise ValueError("Incomplete scenario slot coverage")
                # Conservative aggregate exposure bound for all workers, in scaled concentration-minutes.
                if max(values) * self.slot_count * 30 * len(workers) > MAX_INT:
                    raise ValueError("Exposure coefficient overflow")
        if sum(w.baseline_pay_paise for w in self.workers if w.baseline_pay_paise is not None) > MAX_INT:
            raise ValueError("Baseline pay aggregate overflow")
        return self

    def canonical_payload(self):
        result = self.model_dump()
        for field, keys in (
            ("workers", ("worker_id",)), ("tasks", ("task_id",)), ("zones", ("zone_id",)),
            ("dependencies", ("predecessor_task_id", "successor_task_id")),
            ("baseline_assignments", ("worker_id", "start_slot", "task_id")),
            ("scenarios", ("scenario_name",)),
        ):
            result[field].sort(key=lambda row: tuple(row[key] for key in keys))
        for worker in result["workers"]:
            worker["skills"].sort()
            worker["prohibited_zones"].sort()
        return result
