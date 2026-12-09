"""IMP-021 execution evidence contract checks; contains no optimization expressions."""
from datetime import datetime
from zoneinfo import ZoneInfo


def check_prefix(request, prefix):
    inputs, policy = request.materialize()
    if prefix.request_fingerprint != request.base_fingerprint:
        raise ValueError("ExecutionPrefixContract request_fingerprint mismatch")
    if (prefix.organization_id != inputs.organization_id or datetime.fromisoformat(prefix.horizon_start) != datetime.fromisoformat(inputs.horizon_start)
            or prefix.executed_date != datetime.fromisoformat(inputs.horizon_start).astimezone(ZoneInfo(inputs.timezone)).date().isoformat()
            or not 0 <= prefix.current_slot <= inputs.slot_count):
        raise ValueError("Execution prefix horizon/date/scope mismatch")
    workers = {w.worker_id:w for w in inputs.workers}
    tasks = {t.task_id:t for t in inputs.tasks}
    zones = {z.zone_id for z in inputs.zones}
    if len(prefix.workers)!=len(workers) or {w.worker_id for w in prefix.workers}!=set(workers):
        raise ValueError("Execution prefix exact worker coverage required")
    if set(prefix.remaining_demand_slots)!=set(tasks):
        raise ValueError("Execution prefix exact remaining demand coverage required")
    completed = {t:set() for t in tasks}
    for worker in prefix.workers:
        if len(worker.slots)!=prefix.current_slot or {r.slot for r in worker.slots}!=set(range(prefix.current_slot)):
            raise ValueError("Incomplete or duplicate execution prefix")
        location=workers[worker.worker_id].home_zone_id
        count=rest=0
        worked=set(worker.worked_slots)
        outdoor=set(worker.outdoor_work_slots)
        resets=set(worker.rest_reset_slots)
        if (len(worked)!=len(worker.worked_slots) or not worked<=set(range(prefix.current_slot))
                or not outdoor<=worked or not resets<=set(range(prefix.current_slot))):
            raise ValueError("Invalid historical work/rest evidence")
        for row in sorted(worker.slots,key=lambda r:r.slot):
            if row.state=="off_duty":
                if row.zone_id is not None or row.task_id is not None or row.realized_exposure_scaled or row.slot in worked:
                    raise ValueError("Invalid historical off-duty state")
                count=rest=0
            else:
                if row.zone_id not in zones:
                    raise ValueError("Historical location missing")
                if row.state=="travel":
                    if row.travel_end_zone_id not in zones:
                        raise ValueError("Historical travel end location required")
                    location=row.travel_end_zone_id
                elif row.zone_id!=location:
                    raise ValueError("Historical state teleports")
                if row.state=="break":
                    rest+=1
                    if row.slot in worked:
                        raise ValueError("Historical break cannot be work")
                    if row.slot in resets:
                        count=0
                else:
                    rest=0
                    count+=row.slot in worked
            if row.slot in resets and row.state!="break":
                raise ValueError("Rest reset requires actual break evidence")
            if row.state=="on_task":
                if row.task_id not in tasks or row.slot not in worked:
                    raise ValueError("Historical task/work evidence missing")
                completed[row.task_id].add(row.slot)
            elif row.task_id is not None or row.roles:
                raise ValueError("Historical non-task assignment")
        if (location!=worker.boundary_zone_id or count!=worker.accumulated_work_slots
                or rest!=worker.accumulated_rest_slots):
            raise ValueError("Historical boundary work/rest/location mismatch")
    for tid,task in tasks.items():
        if prefix.remaining_demand_slots[tid]+len(completed[tid])!=task.duration_minutes//30:
            raise ValueError("Historical/remaining task demand is not conserved")
    return prefix


def worker_prefix(prefix, worker_id):
    return next(w for w in prefix.workers if w.worker_id==worker_id) if prefix else None

