"""B04 Wave 1 mathematical core. Candidate release requires independent validation."""
from .contracts import SolveRequest, SolverPolicy, SolveResult, Target, ExecutionPrefixContract, WorkerExecutionPrefix, ExecutionPrefixSlot
from .cpsat_model import build_model, discover_targets, solve, solve_target
from .validator import validate_candidate, ValidationResult, ValidatedCandidate
from .greedy import greedy, GreedyResult
from .pareto import filter_candidates, scenario_diagnostics, ParetoResult

__all__ = ["ExecutionPrefixContract", "WorkerExecutionPrefix", "ExecutionPrefixSlot","SolveRequest", "SolverPolicy", "SolveResult", "Target",
           "build_model", "discover_targets", "solve", "solve_target",
           "validate_candidate", "ValidationResult", "ValidatedCandidate", "greedy", "GreedyResult",
           "filter_candidates", "scenario_diagnostics", "ParetoResult"]

