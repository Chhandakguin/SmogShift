"""Validated Pareto alternatives and V01 diagnostics; no automatic recommendation."""
from dataclasses import dataclass
import time

from .contracts import Candidate, SolveRequest, Target
from .validator import ValidatedCandidate, validate_candidate


@dataclass(frozen=True)
class ScenarioDiagnostics:
    duplicates: tuple[tuple[str,str], ...]
    pointwise_dominance: tuple[tuple[str,str], ...]
    retained: tuple[str, ...]


def scenario_diagnostics(request: SolveRequest) -> ScenarioDiagnostics:
    """Report severe >= mild in every zone/slot, without deleting either scenario."""
    inputs,_=request.materialize()
    scenarios=inputs.scenarios
    vectors={s.scenario_name:tuple(v for z in sorted(s.pm25_tenths_ug_m3)
                                  for v in s.pm25_tenths_ug_m3[z]) for s in scenarios}
    duplicates=[]
    dominance=[]
    names=list(vectors)
    for i,a in enumerate(names):
        for b in names[i+1:]:
            x,y=vectors[a],vectors[b]
            if x==y:
                duplicates.append((a,b))
            elif all(v>=w for v,w in zip(x,y)):
                dominance.append((a,b))
            elif all(w>=v for v,w in zip(x,y)):
                dominance.append((b,a))
    return ScenarioDiagnostics(tuple(duplicates),tuple(dominance),tuple(names))


@dataclass(frozen=True)
class ParetoResult:
    alternatives: tuple[ValidatedCandidate, ...]
    rejected: tuple[tuple[str,tuple[str,...]], ...]
    scenarios: ScenarioDiagnostics
    recommendation: None = None
    recommendation_reason: str = "No approved automatic selection policy; human review required"


def filter_candidates(request: SolveRequest, target: Target,
                      candidates: tuple[Candidate | ValidatedCandidate, ...]) -> ParetoResult:
    """Revalidate at consumption; compare only the same immutable request and target.

    Minimize all declared adverse metrics, maximize capped earnings and task priority.
    No scalar weights or stable-ID selection between genuinely different alternatives.
    """
    deadline=time.monotonic()+request.budget.validation_seconds
    accepted=[]
    rejected=[]
    signatures={}
    for supplied in candidates:
        try:
            candidate=Candidate.model_validate_json(supplied.candidate_json) if isinstance(supplied,ValidatedCandidate) else supplied
            report=validate_candidate(request,candidate,expected_target=target,
                                      timeout_seconds=max(0.,deadline-time.monotonic()))
            if not report.is_valid:
                rejected.append((candidate.candidate_id,report.violations))
                continue
            signature=tuple(sorted((s.worker_id,s.slot,s.state,s.zone_id,s.task_id,s.roles) for s in candidate.slots))
            if signature in signatures:
                index=signatures[signature]
                # IDs only break ties for identical schedules.
                if candidate.candidate_id<accepted[index][0].candidate_id:
                    accepted[index]=(candidate,report.validated)
            else:
                signatures[signature]=len(accepted)
                accepted.append((candidate,report.validated))
        except (ValueError,TypeError,AttributeError) as exc:
            rejected.append(("<malformed>",(str(exc),)))
    def vector(candidate):
        m=candidate.metrics
        return tuple(m[k] for k in ("Z","M","F") if k in m)+(-m["B"],m["G"],-m["T"],-m["U"],
            m["S02"],m["S03"],m["S04"],m["S05"])
    alternatives=[]
    for candidate,validated in accepted:
        v=vector(candidate)
        if not any(all(a<=b for a,b in zip(vector(other),v)) and vector(other)!=v
                   for other,_ in accepted):
            alternatives.append(validated)
    return ParetoResult(tuple(alternatives),tuple(rejected),scenario_diagnostics(request))

