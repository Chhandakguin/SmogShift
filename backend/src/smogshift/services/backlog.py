"""7-day rolling work backlog conservation, individual task dates, and verified TaskExecution completion.

Mathematical intent & units (V5.0 H24 / H36 proposed):
- All backlog demand and completion quantities are expressed in task-minutes (not aggregate worker-minutes).
- The rolling horizon is strictly [horizon_start_date, horizon_start_date + 6 days] inclusive.
- Completed/cancelled historical tasks and future tasks beyond the 7-day window are excluded from the window
  summary. Unresolved overdue demand carries forward, while cumulative verified execution on relevant tasks
  (including prior days' verified executions up to window_end) is preserved when the window rolls forward.
- Multi-worker (crew) tasks (required_workers > 1) require slot-level WorkerSlotExecution co-execution
  evidence reconciled 1-to-1 with verified TaskExecution rows (30 minutes per fully staffed slot) so
  completed task duration is never inferred from aggregate worker-minutes alone.
- Caller retains transaction ownership: this module flushes changes without calling session.commit().
"""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from smogshift.database.models import Task, TaskExecution, Worker, WorkerSlotExecution

SLOT_MINUTES = 30
VALID_TASK_STATUSES: frozenset[str] = frozenset({"pending", "in_progress", "completed", "deferred", "cancelled"})
COMPLETABLE_TASK_STATUSES: frozenset[str] = frozenset({"pending", "in_progress"})
EXCLUDED_BACKLOG_STATUSES: frozenset[str] = frozenset({"completed", "cancelled", "deferred"})


def _require_horizon_start_date(horizon_start_date: Any) -> tuple[date, date]:
    """Validate mandatory horizon_start_date and return inclusive 7-day window [start, start + 6 days]."""
    if not isinstance(horizon_start_date, date) or isinstance(horizon_start_date, datetime):
        raise ValueError("Mandatory horizon_start_date (datetime.date) is required for 7-day backlog scope.")
    return horizon_start_date, horizon_start_date + timedelta(days=6)


def _require_positive_int(value: Any, *, field_name: str, context: str) -> int:
    """Require an explicit positive integer (reject None, bool, float, str, <= 0)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{context} requires explicit positive integer {field_name}; got {value!r}.")
    return value


def _require_non_negative_int(value: Any, *, field_name: str, context: str) -> int:
    """Require an explicit non-negative integer (reject None, bool, float, str, < 0)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{context} requires explicit non-negative integer {field_name}; got {value!r}.")
    return value


def _require_bool(value: Any, *, field_name: str, context: str) -> bool:
    """Validate an explicit boolean input flag (rejects None, ints, strings)."""
    if not isinstance(value, bool):
        raise ValueError(f"{context} requires explicit boolean {field_name}; got {value!r}.")
    return value


def _parse_iso_date(raw_date: Any, *, label: str) -> date:
    """Parse an explicit ISO YYYY-MM-DD date string."""
    if not isinstance(raw_date, str) or not raw_date.strip():
        raise ValueError(f"{label} missing explicit ISO scheduled/executed date for 7-day backlog scope.")
    try:
        return date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ValueError(f"{label} has invalid ISO date {raw_date!r}.") from exc


def _parse_window_date(raw_date: Any, *, window_start: date, window_end: date, label: str) -> date:
    """Parse an explicit ISO YYYY-MM-DD date and verify it falls inside [window_start, window_end]."""
    parsed = _parse_iso_date(raw_date, label=label)
    if not (window_start <= parsed <= window_end):
        raise ValueError(
            f"{label} date {parsed.isoformat()} outside 7-day rolling window "
            f"[{window_start.isoformat()}, {window_end.isoformat()}]."
        )
    return parsed


def _parse_cumulative_execution_date(raw_date: Any, *, window_end: date, label: str) -> date:
    """Parse an execution date, allowing prior-day cumulative history while rejecting dates past window_end."""
    parsed = _parse_iso_date(raw_date, label=label)
    if parsed > window_end:
        raise ValueError(
            f"{label} date {parsed.isoformat()} is after 7-day rolling window end {window_end.isoformat()}."
        )
    return parsed


def _resolve_verified_task_minutes(
    task: Task,
    verified_execs: list[TaskExecution],
    slot_execs: list[WorkerSlotExecution],
    *,
    window_end: date,
) -> int:
    """Resolve cumulative verified completed task-minutes for a task without crew-minute double-counting.

    Rules:
    - Every verified TaskExecution must have positive integer executed_minutes and executed_date <= window_end,
      preserving cumulative verified execution from earlier days when the planning window rolls forward.
    - For crew tasks (required_workers > 1), aggregate worker-minutes alone are ambiguous and MUST be rejected;
      slot-level WorkerSlotExecution records (activity_state == "on_task") must reconcile 1-to-1 with
      verified TaskExecution minutes per (worker_id, executed_date) and prove exact required_workers
      co-execution in every executed (executed_date, slot_index), yielding SLOT_MINUTES per verified crew slot.
    - For single-worker tasks (required_workers == 1), a single worker's verified TaskExecution rows directly
      measure task-minutes (supporting partial sub-slot completions); if multiple distinct workers have
      verified executions on the task, slot-level WorkerSlotExecution evidence is required to prove
      non-overlapping execution without double-counting.
    """
    required_workers = _require_positive_int(
        task.required_workers,
        field_name="required_workers",
        context=f"Task {task.task_id!r}",
    )

    if not verified_execs:
        if slot_execs:
            raise ValueError(
                f"Task {task.task_id!r} has WorkerSlotExecution rows without matching verified TaskExecution evidence."
            )
        return 0

    verified_by_worker_date: dict[tuple[str, str], int] = {}
    distinct_workers: set[str] = set()
    for ex in verified_execs:
        if not isinstance(ex.worker_id, str) or not ex.worker_id.strip():
            raise ValueError(f"TaskExecution {ex.execution_id!r} missing valid worker_id.")
        mins = _require_positive_int(
            ex.executed_minutes,
            field_name="executed_minutes",
            context=f"TaskExecution {ex.execution_id!r}",
        )
        _parse_cumulative_execution_date(
            ex.executed_date,
            window_end=window_end,
            label=f"TaskExecution {ex.execution_id!r}",
        )
        key = (ex.worker_id, ex.executed_date)
        verified_by_worker_date[key] = verified_by_worker_date.get(key, 0) + mins
        distinct_workers.add(ex.worker_id)

    requires_slot_proof = required_workers > 1 or len(distinct_workers) > 1
    if not requires_slot_proof and not slot_execs:
        # Single-worker task with one verified worker: worker-minutes == task-minutes.
        return sum(verified_by_worker_date.values())

    if not slot_execs:
        raise ValueError(
            f"Ambiguous or insufficient execution evidence for task {task.task_id!r} "
            f"(required_workers={required_workers}, distinct_workers={len(distinct_workers)}): "
            "cannot infer completed task duration from aggregate worker-minutes alone without "
            "matching WorkerSlotExecution slot evidence."
        )

    slot_workers: dict[tuple[str, int], set[str]] = {}
    slot_minutes_by_worker_date: dict[tuple[str, str], int] = {}
    for row in slot_execs:
        if row.slot_index < 0:
            raise ValueError(f"WorkerSlotExecution {row.slot_exec_id!r} has negative slot_index {row.slot_index}.")
        _parse_cumulative_execution_date(
            row.executed_date,
            window_end=window_end,
            label=f"WorkerSlotExecution {row.slot_exec_id!r}",
        )
        slot_key = (row.executed_date, row.slot_index)
        workers_in_slot = slot_workers.setdefault(slot_key, set())
        if row.worker_id in workers_in_slot:
            raise ValueError(
                f"Duplicate WorkerSlotExecution for worker {row.worker_id!r} on task {task.task_id!r} "
                f"at {slot_key}."
            )
        workers_in_slot.add(row.worker_id)
        wd_key = (row.worker_id, row.executed_date)
        slot_minutes_by_worker_date[wd_key] = slot_minutes_by_worker_date.get(wd_key, 0) + SLOT_MINUTES

    if slot_minutes_by_worker_date != verified_by_worker_date:
        raise ValueError(
            f"Inconsistent execution evidence for task {task.task_id!r}: "
            "verified TaskExecution minutes do not reconcile 1-to-1 with WorkerSlotExecution slots."
        )

    for slot_key, workers_in_slot in sorted(slot_workers.items()):
        if len(workers_in_slot) != required_workers:
            raise ValueError(
                f"Insufficient or over-staffed crew execution evidence for task {task.task_id!r} at {slot_key}: "
                f"observed {len(workers_in_slot)} worker(s), required {required_workers}."
            )

    # Each verified fully staffed task slot contributes exactly SLOT_MINUTES (never multiplied by crew size).
    return len(slot_workers) * SLOT_MINUTES


def get_backlog_summary(
    session: Session,
    *,
    organization_id: str,
    horizon_start_date: date,
    original_demand_minutes: int | None = None,
) -> dict[str, Any]:
    """Compute 7-day backlog conservation summary in task-minutes for tasks scheduled in [horizon, horizon+6]."""
    window_start, window_end = _require_horizon_start_date(horizon_start_date)
    if original_demand_minutes is not None:
        _require_non_negative_int(
            original_demand_minutes,
            field_name="original_demand_minutes",
            context="get_backlog_summary",
        )

    all_tasks = session.scalars(select(Task).where(Task.organization_id == organization_id)).all()
    all_org_task_ids: set[str] = {t.task_id for t in all_tasks}
    window_tasks: list[Task] = []
    window_tasks_by_id: dict[str, Task] = {}

    for t in all_tasks:
        t_date = _parse_iso_date(t.scheduled_date, label=f"Task {t.task_id!r}")
        if t_date > window_end or (t_date < window_start and t.status in {"completed", "cancelled"}):
            # Carry unresolved overdue demand; retain its original date and cumulative execution.
            continue
        if t.status not in VALID_TASK_STATUSES:
            raise ValueError(f"Task {t.task_id!r} has invalid status {t.status!r}.")
        _require_positive_int(
            t.original_demand_minutes,
            field_name="original_demand_minutes",
            context=f"Task {t.task_id!r}",
        )
        window_tasks.append(t)
        window_tasks_by_id[t.task_id] = t

    org_worker_ids = set(
        session.scalars(select(Worker.worker_id).where(Worker.organization_id == organization_id)).all()
    )

    verified_execs = session.scalars(
        select(TaskExecution).where(
            TaskExecution.organization_id == organization_id,
            TaskExecution.verification_status == "verified",
        )
    ).all()
    verified_by_task: dict[str, list[TaskExecution]] = {}
    for ex in verified_execs:
        if ex.task_id not in all_org_task_ids:
            raise ValueError(
                f"Verified TaskExecution {ex.execution_id!r} references task {ex.task_id!r} "
                f"not belonging to organization {organization_id!r}."
            )
        if ex.worker_id not in org_worker_ids:
            raise ValueError(
                f"Verified TaskExecution {ex.execution_id!r} references worker {ex.worker_id!r} "
                f"not belonging to organization {organization_id!r}."
            )
        if ex.task_id in window_tasks_by_id:
            verified_by_task.setdefault(ex.task_id, []).append(ex)

    slot_execs = session.scalars(
        select(WorkerSlotExecution).where(
            WorkerSlotExecution.organization_id == organization_id,
            WorkerSlotExecution.activity_state == "on_task",
        )
    ).all()
    slots_by_task: dict[str, list[WorkerSlotExecution]] = {}
    for row in slot_execs:
        if not row.task_id or row.task_id not in all_org_task_ids:
            raise ValueError(
                f"WorkerSlotExecution {row.slot_exec_id!r} references unknown or cross-org task {row.task_id!r}."
            )
        if row.worker_id not in org_worker_ids:
            raise ValueError(
                f"WorkerSlotExecution {row.slot_exec_id!r} references cross-org worker {row.worker_id!r}."
            )
        if row.task_id in window_tasks_by_id:
            slots_by_task.setdefault(row.task_id, []).append(row)

    completed = 0
    remaining = 0
    deferred = 0
    for t in window_tasks:
        demand = _require_positive_int(
            t.original_demand_minutes,
            field_name="original_demand_minutes",
            context=f"Task {t.task_id!r}",
        )
        exec_mins = _resolve_verified_task_minutes(
            t,
            verified_by_task.get(t.task_id, []),
            slots_by_task.get(t.task_id, []),
            window_end=window_end,
        )
        if exec_mins > demand:
            raise ValueError(
                f"Task {t.task_id!r} verified completed task-minutes {exec_mins} exceed "
                f"original_demand_minutes {demand}."
            )
        if t.status == "cancelled":
            if exec_mins > 0:
                raise ValueError(
                    f"Cancelled task {t.task_id!r} has {exec_mins} verified execution minutes; conflicting state."
                )
            continue

        completed += exec_mins
        unexecuted = demand - exec_mins
        if t.status == "deferred":
            if unexecuted == 0:
                raise ValueError(f"Deferred task {t.task_id!r} is already fully executed ({exec_mins}/{demand}).")
            deferred += unexecuted
        elif t.status == "completed":
            if exec_mins < demand:
                raise ValueError(
                    f"Task {t.task_id!r} marked completed with only {exec_mins}/{demand} verified task-minutes."
                )
        else:
            remaining += unexecuted

    observed_total = completed + remaining + deferred
    if original_demand_minutes is not None and observed_total != original_demand_minutes:
        raise ValueError(
            f"Backlog conservation violated: {observed_total} != original demand {original_demand_minutes}."
        )
    return {
        "completed_minutes": completed,
        "remaining_minutes": remaining,
        "deferred_minutes": deferred,
        "total_legitimate_minutes": observed_total,
    }


def filter_ready_seven_day_backlog(
    tasks: list[dict[str, Any]],
    *,
    horizon_start_date: date,
) -> list[dict[str, Any]]:
    """Validate 7-day scope, explicit positive int demand, and caller-supplied readiness/eligibility inputs."""
    window_start, window_end = _require_horizon_start_date(horizon_start_date)
    ready: list[dict[str, Any]] = []
    for t in tasks:
        task_label = f"Task {t.get('task_id')!r}"
        _parse_window_date(
            t.get("scheduled_date"),
            window_start=window_start,
            window_end=window_end,
            label=task_label,
        )
        demand = _require_positive_int(
            t.get("original_demand_minutes"),
            field_name="original_demand_minutes",
            context=task_label,
        )
        backlog_ready = _require_bool(
            t.get("backlog_ready"),
            field_name="backlog_ready",
            context=task_label,
        )
        regulatory_eligible = _require_bool(
            t.get("regulatory_eligible"),
            field_name="regulatory_eligible",
            context=task_label,
        )

        status = t.get("status", "pending")
        if not isinstance(status, str) or status not in VALID_TASK_STATUSES:
            raise ValueError(f"{task_label} has invalid status {status!r}.")

        raw_verified = t.get("verified_executed_minutes")
        raw_remaining = t.get("remaining_demand_minutes")
        remaining_demand = demand
        if raw_verified is not None:
            verified = _require_non_negative_int(
                raw_verified,
                field_name="verified_executed_minutes",
                context=task_label,
            )
            if verified > demand:
                raise ValueError(
                    f"{task_label} verified_executed_minutes {verified} exceed original_demand_minutes {demand}."
                )
            remaining_demand = demand - verified
        if raw_remaining is not None:
            rem = _require_non_negative_int(
                raw_remaining,
                field_name="remaining_demand_minutes",
                context=task_label,
            )
            if rem > demand:
                raise ValueError(
                    f"{task_label} remaining_demand_minutes {rem} exceed original_demand_minutes {demand}."
                )
            if raw_verified is not None and rem != remaining_demand:
                raise ValueError(
                    f"{task_label} inconsistent demand conservation: "
                    f"verified ({raw_verified}) + remaining ({rem}) != original ({demand})."
                )
            remaining_demand = rem

        if status in EXCLUDED_BACKLOG_STATUSES or remaining_demand == 0:
            continue
        # Readiness flags are validated caller inputs, not independent execution or regulatory evidence.
        if backlog_ready and regulatory_eligible:
            ready.append(t)
    return ready


def apply_proposed_schedule_to_backlog(
    session: Session,
    *,
    organization_id: str,
    horizon_start_date: date,
    proposed_plan_id: str | None = None,
) -> dict[str, Any]:
    """Proposed schedules NEVER consume backlog demand (H36 proposed); returns unchanged 7-day summary."""
    _ = proposed_plan_id
    return get_backlog_summary(
        session,
        organization_id=organization_id,
        horizon_start_date=horizon_start_date,
    )


def record_task_completion(
    session: Session,
    *,
    organization_id: str,
    task_id: str,
    execution_id: str,
    horizon_start_date: date,
) -> Task:
    """Advance task completion backed ONLY by verified execution evidence (replay-safe, caller-owned txn)."""
    window_start, window_end = _require_horizon_start_date(horizon_start_date)
    if not isinstance(execution_id, str) or not execution_id.strip():
        raise ValueError("Verified TaskExecution ID is required to complete backlog task.")

    exec_rec = session.scalars(
        select(TaskExecution).where(
            TaskExecution.organization_id == organization_id,
            TaskExecution.execution_id == execution_id,
            TaskExecution.task_id == task_id,
            TaskExecution.verification_status == "verified",
        )
    ).one_or_none()
    if exec_rec is None:
        raise ValueError(f"Verified TaskExecution {execution_id!r} for task {task_id!r} not found.")
    _require_positive_int(
        exec_rec.executed_minutes,
        field_name="executed_minutes",
        context=f"TaskExecution {execution_id!r}",
    )
    _parse_window_date(
        exec_rec.executed_date,
        window_start=window_start,
        window_end=window_end,
        label=f"TaskExecution {execution_id!r}",
    )

    worker_row = session.scalars(
        select(Worker).where(
            Worker.organization_id == organization_id,
            Worker.worker_id == exec_rec.worker_id,
        )
    ).one_or_none()
    if worker_row is None:
        raise ValueError(
            f"TaskExecution {execution_id!r} references worker {exec_rec.worker_id!r} "
            f"not belonging to organization {organization_id!r}."
        )

    task = session.scalars(
        select(Task).where(Task.organization_id == organization_id, Task.task_id == task_id)
    ).one_or_none()
    if task is None:
        raise LookupError(f"Task {task_id!r} not found in organization {organization_id!r}.")

    _parse_cumulative_execution_date(
        task.scheduled_date,
        window_end=window_end,
        label=f"Task {task_id!r}",
    )
    demand = _require_positive_int(
        task.original_demand_minutes,
        field_name="original_demand_minutes",
        context=f"Task {task_id!r}",
    )

    if task.status == "completed":
        raise ValueError(f"Task {task_id!r} is already completed; duplicate consumption blocked (H36).")
    if task.status not in COMPLETABLE_TASK_STATUSES:
        raise ValueError(
            f"Task {task_id!r} has non-completable status {task.status!r}; "
            "only pending or in_progress tasks may transition via verified completion."
        )

    verified_execs = session.scalars(
        select(TaskExecution).where(
            TaskExecution.organization_id == organization_id,
            TaskExecution.task_id == task_id,
            TaskExecution.verification_status == "verified",
        )
    ).all()
    org_worker_ids = set(
        session.scalars(select(Worker.worker_id).where(Worker.organization_id == organization_id)).all()
    )
    for ex in verified_execs:
        if ex.worker_id not in org_worker_ids:
            raise ValueError(
                f"Verified TaskExecution {ex.execution_id!r} references cross-org worker {ex.worker_id!r}."
            )

    slot_execs = session.scalars(
        select(WorkerSlotExecution).where(
            WorkerSlotExecution.organization_id == organization_id,
            WorkerSlotExecution.task_id == task_id,
            WorkerSlotExecution.activity_state == "on_task",
        )
    ).all()
    for row in slot_execs:
        if row.worker_id not in org_worker_ids:
            raise ValueError(
                f"WorkerSlotExecution {row.slot_exec_id!r} references cross-org worker {row.worker_id!r}."
            )

    total_verified = _resolve_verified_task_minutes(
        task,
        verified_execs,
        slot_execs,
        window_end=window_end,
    )
    if total_verified > demand:
        raise ValueError(
            f"Verified completed task-minutes {total_verified} exceed original_demand_minutes {demand} "
            f"for task {task_id!r}."
        )

    # Replay-safe set-based transition: re-invoking with the same partial execution_id recomputes
    # total_verified from persisted verified records rather than incrementing a mutable counter.
    # Caller retains transaction ownership (flush only, no commit).
    task.status = "completed" if total_verified == demand else "in_progress"
    session.flush()
    return task


def require_releasable_backlog(session, *, organization_id, task_id, horizon_start_date, expected_remaining_minutes):
    """Reviewed release cannot resurrect cancelled/completed demand or caller-invented remainder."""
    start, end = _require_horizon_start_date(horizon_start_date)
    task = session.scalars(select(Task).where(Task.organization_id == organization_id,
        Task.task_id == task_id)).one_or_none()
    if task is None or task.status not in {"pending", "in_progress", "deferred"}:
        raise ValueError("Backlog task has no releasable unresolved demand")
    _parse_cumulative_execution_date(task.scheduled_date,window_end=end,label=f"Task {task_id!r}")
    demand = _require_positive_int(task.original_demand_minutes,field_name="original_demand_minutes",context=task_id)
    executions = session.scalars(select(TaskExecution).where(TaskExecution.organization_id == organization_id,
        TaskExecution.task_id == task_id,TaskExecution.verification_status == "verified")).all()
    slots = session.scalars(select(WorkerSlotExecution).where(WorkerSlotExecution.organization_id == organization_id,
        WorkerSlotExecution.task_id == task_id,WorkerSlotExecution.activity_state == "on_task")).all()
    completed = _resolve_verified_task_minutes(task,executions,slots,window_end=end)
    if demand-completed <= 0 or demand-completed != expected_remaining_minutes:
        raise ValueError("Backlog input remainder differs from persisted verified execution")
    return task
