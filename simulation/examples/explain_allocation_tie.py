"""Selected-plan conflict is not intrinsic infeasibility: a minimal synthetic case."""
import ortools
from ortools.linear_solver import pywraplp


def main():
    solver = pywraplp.Solver.CreateSolver("SCIP")
    if solver is None:
        raise RuntimeError("SCIP unavailable")
    a, b = solver.BoolVar("A"), solver.BoolVar("B")
    solver.Add(a + b <= 1)
    solver.Maximize(a + b)
    assert solver.Solve() == pywraplp.Solver.OPTIMAL
    optimum = round(solver.Objective().Value())
    solver.Add(a + b == optimum)
    solver.Maximize(a)
    assert solver.Solve() == pywraplp.Solver.OPTIMAL
    selected = (round(a.solution_value()), round(b.solution_value()))
    # Remove the tie-break objective to test an equally sized counterfactual.
    solver.Maximize(b)
    assert solver.Solve() == pywraplp.Solver.OPTIMAL
    counterfactual = (round(a.solution_value()), round(b.solution_value()))
    assert optimum == 1 and selected == (1, 0) and counterfactual == (0, 1)
    print(f"OR-Tools {ortools.__version__}; optimum count {optimum}")
    print(f"ID preference selects A/B={selected}; equally sized alternative A/B={counterfactual}")
    print("B is excluded by this tie-break, not intrinsically infeasible.")


if __name__ == "__main__":
    main()
