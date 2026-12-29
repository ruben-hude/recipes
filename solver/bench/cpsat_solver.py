"""The linear model of highs_solver.py solved by OR-Tools CP-SAT, as a reference. Same output protocol."""
import argparse
import json
import time

START = time.perf_counter()

import numpy as np  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

from highs_solver import INF, build, emit  # noqa: E402


class Printer(cp_model.CpSolverSolutionCallback):
    def __init__(self, x, slot, recipe, portion, slots):
        super().__init__()
        self.x, self.slot, self.recipe, self.portion, self.slots = x, slot, recipe, portion, slots

    def on_solution_callback(self):
        menu = [None] * self.slots
        for j, var in enumerate(self.x):
            if self.boolean_value(var):
                menu[self.slot[j]] = [int(self.recipe[j]), int(self.portion[j])]
        emit(time.perf_counter() - START, menu)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('instance')
    parser.add_argument('--time', type=float, default=10)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--threads', type=int, default=1)
    parser.add_argument('--explain', action='store_true')
    args = parser.parse_args()
    with open(args.instance) as file:
        inst = json.load(file)
    m, slot, recipe, portion = build(inst, args.explain, False, 0, args.seed)
    model = cp_model.CpModel()
    cost, upper = np.concatenate(m.cost), np.concatenate(m.upper)
    unbounded = 10**9
    variables = [model.new_int_var(0, int(min(u, unbounded)), '') for u in upper]
    for i, (cols, vals) in enumerate(_rows(m)):
        lo = cp_model.INT_MIN if m.lo[i] == -INF else int(m.lo[i])
        hi = cp_model.INT_MAX if m.hi[i] == INF else int(m.hi[i])
        model.add_linear_constraint(cp_model.LinearExpr.weighted_sum([variables[c] for c in cols], vals), lo, hi)
    used = np.flatnonzero(cost)
    model.minimize(cp_model.LinearExpr.weighted_sum([variables[c] for c in used], [int(cost[c]) for c in used]))
    solver = cp_model.CpSolver()
    built = time.perf_counter() - START
    solver.parameters.max_time_in_seconds = max(0.1, args.time - built)
    solver.parameters.num_workers = args.threads
    solver.parameters.random_seed = args.seed
    status = solver.solve(model, Printer(variables[:len(slot)], slot, recipe, portion, len(inst['slots'])))
    sign = -1 if args.explain else 1
    result = {'solver': 'cp-sat', 'status': solver.status_name(status), 'build_s': round(built, 3)}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result.update(claimed=sign * round(solver.objective_value), bound=sign * solver.best_objective_bound)
    print(json.dumps(result))


def _rows(m):
    rows, cols, vals = (np.concatenate(a) for a in (m.rows, m.cols, m.vals))
    order = np.argsort(rows, kind='stable')
    limits = np.searchsorted(rows[order], np.arange(len(m.lo) + 1))
    for a, b in zip(limits, limits[1:]):
        yield cols[order[a:b]].tolist(), vals[order[a:b]].astype(int).tolist()


if __name__ == '__main__':
    main()
