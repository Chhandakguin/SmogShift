"""Wave 1 health and CP-SAT smoke tests."""

from ortools.sat.python import cp_model

from smogshift.api.main import health


def test_health_endpoint() -> None:
    """Verify health handler returns expected HealthResponse payload."""
    result = health()
    assert result.status == "ok"
    assert result.service == "smogshift-api"


def test_cpsat_smoke() -> None:
    """Verify OR-Tools CP-SAT solves a tiny binary assignment problem."""
    model = cp_model.CpModel()
    x = model.new_bool_var("x")
    y = model.new_bool_var("y")
    model.add(x + y == 1)
    model.maximize(x)

    solver = cp_model.CpSolver()
    status = solver.solve(model)
    assert status == cp_model.OPTIMAL
    assert solver.value(x) == 1
    assert solver.value(y) == 0
