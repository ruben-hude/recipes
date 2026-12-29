"""Full menu model as a MILP, solved by HiGHS (highspy).

Prints one JSON line per improving menu, {"t", "menu"}, then the final result: the caller may kill the process at any time.

Binaries x[s, r, q] choose the recipe and the portion of each slot; everything else follows linearly.
"""
import argparse
import json
import resource
import time

START = time.perf_counter()

import highspy  # noqa: E402
import numpy as np  # noqa: E402

from instance import in_window, relaxable, subsample  # noqa: E402

INF = highspy.kHighsInf


class Milp:
    """Column and row store, handed over to HiGHS in one call."""

    def __init__(self):
        self.cost, self.upper, self.integer = [], [], []
        self.lo, self.hi = [], []
        self.rows, self.cols, self.vals = [], [], []

    def columns(self, cost, upper, integer):
        first = sum(map(len, self.cost))
        cost = np.atleast_1d(np.asarray(cost, float))
        self.cost.append(cost)
        self.upper.append(np.full(len(cost), upper, float))
        self.integer.append(np.full(len(cost), integer))
        return first if len(cost) == 1 else np.arange(first, first + len(cost))

    def row(self, lo, hi, *terms):
        for cols, vals in terms:
            cols = np.atleast_1d(cols)
            self.cols.append(cols)
            self.vals.append(np.broadcast_to(np.asarray(vals, float), cols.shape))
            self.rows.append(np.full(cols.shape, len(self.lo)))
        self.lo.append(-INF if lo is None else lo)
        self.hi.append(INF if hi is None else hi)

    def load(self, highs):
        rows, cols, vals = (np.concatenate(a) for a in (self.rows, self.cols, self.vals))
        keep = vals != 0
        rows, cols, vals = rows[keep], cols[keep], vals[keep]
        order = np.argsort(rows, kind='stable')
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = sum(map(len, self.cost)), len(self.lo)
        lp.col_cost_ = np.concatenate(self.cost)
        lp.col_lower_ = np.zeros(lp.num_col_)
        lp.col_upper_ = np.concatenate(self.upper)
        lp.row_lower_, lp.row_upper_ = np.array(self.lo, float), np.array(self.hi, float)
        lp.integrality_ = [highspy.HighsVarType.kInteger if i else highspy.HighsVarType.kContinuous
                           for i in np.concatenate(self.integer)]
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_ = np.searchsorted(rows[order], np.arange(lp.num_row_ + 1))
        lp.a_matrix_.index_ = cols[order]
        lp.a_matrix_.value_ = vals[order]
        highs.passModel(lp)
        return {'columns': lp.num_col_, 'integers': int(sum(i.sum() for i in self.integer)), 'rows': lp.num_row_,
                'nonzeros': len(vals)}


def build(inst, explain, strong, perturb, seed):
    m = Milp()
    slots, portions = inst['slots'], np.array(inst['portions'])
    slot, recipe, portion = (np.array(a) for a in zip(
        *((i, r, q) for i, s in enumerate(slots) for r in s['domain'] for q in s['portions'])))
    served, day = portions[portion], np.array([s['day'] for s in slots])[slot]
    x_cost = np.zeros(len(slot))
    if inst['taste'] and not explain:
        fixed = np.array([s['fixed'] for s in slots])[slot]
        x_cost += np.where(fixed, 0, inst['taste']['weight'] * np.array(inst['taste']['cost'])[recipe])
    if perturb and not explain:
        noise = np.random.default_rng(seed).random((len(slots), len(inst['cost'])))
        x_cost += perturb * inst['gamma'] / len(slots) * noise[slot, recipe]
    x = m.columns(x_cost, 1, True)
    x = np.atleast_1d(x)
    for i in range(len(slots)):
        m.row(1, 1, (x[slot == i], 1))

    keep = {}
    if explain:
        for name, priority in relaxable(inst):
            keep[name] = m.columns(-priority, 1, True)

    def at_least(name, bound, *terms):  # the left-hand side is never negative
        m.row(*((0, None, *terms, (keep[name], -bound)) if explain else (bound, None, *terms)))

    def at_most(name, bound, worst, *terms):
        if worst > bound:
            m.row(*((None, worst, *terms, (keep[name], worst - bound)) if explain else (None, bound, *terms)))

    def worst_case(values, mask):
        return sum(values[mask & (slot == i)].max(initial=0) for i in range(len(slots)))

    # nutrition
    tables = [(np.array(v)[recipe] * served + 5) // 10 for v in inst['nutrition']]
    for i, rng in enumerate(inst['ranges']):
        mask = np.isin(day, rng['days'])
        values = tables[rng['nutrient']]
        terms = (x[mask], values[mask])
        lo, hi, weight = rng['lo'], rng['hi'], rng['weight']
        if weight is None:
            if lo:
                at_least(f'range:{i}', lo, terms)
            if hi is not None:
                at_most(f'range:{i}', hi, worst_case(values, mask), terms)
        elif not explain:
            if lo:
                m.row(lo, None, terms, (m.columns(weight, INF, False), 1))
            if hi is not None:
                m.row(None, hi, terms, (m.columns(weight, INF, False), -1))

    # variety
    def at_most_per_recipe(name, among, limit):
        mask = np.isin(slot, among)
        order = np.flatnonzero(mask)[np.argsort(recipe[mask], kind='stable')]
        for group in np.split(order, np.flatnonzero(np.diff(recipe[order])) + 1):
            size = len(np.unique(slot[group]))
            if size > limit:
                at_most(name, limit, size, (x[group], 1))

    at_most_per_recipe('max_repeat', range(len(slots)), inst['max_repeat'])
    for window in in_window(inst):
        at_most_per_recipe('min_gap', window, 1)
    for i, c in enumerate(inst['counts']):
        mask = np.isin(slot, c['slots']) & np.isin(recipe, c['recipes'])
        if c['lo']:
            at_least(f'count:{i}', c['lo'], (x[mask], 1))
        at_most(f'count:{i}', c['hi'], len(c['slots']), (x[mask], 1))

    # budget
    if inst['budget']:
        price, limit, weight = np.array(inst['cost'])[recipe] * served, inst['budget']['max'], inst['budget']['weight']
        if weight is None:
            at_most('budget', limit, worst_case(price, np.ones(len(x), bool)), (x, price))
        elif not explain:
            m.row(None, limit, (x, price), (m.columns(weight, INF, False), -1))

    # shopping and expiry
    if not explain and (inst['shopping'] or inst['expiry']):
        where = {}
        for j, r in enumerate(recipe):
            where.setdefault(r, []).append(j)
        uses = {}
        for r, columns in where.items():
            for k, grams in inst['usage'][r]:
                uses.setdefault(k, []).append((np.array(columns), grams))
        for k in uses:
            columns = np.concatenate([c for c, _ in uses[k]])
            uses[k] = columns, np.concatenate([np.full(len(c), g) for c, g in uses[k]]) * served[columns]
        for k, (columns, amount) in uses.items() if inst['shopping'] else ():
            stock, size = inst['stock'][k], inst['package'][k]
            top = sum(amount[slot[columns] == i].max() for i in np.unique(slot[columns]))
            if top <= stock:
                continue
            most = -(-(top - stock) // size)
            buy, bought = m.columns(inst['shopping']['item'], 1, True), m.columns(inst['shopping']['package'], most, True)
            m.row(None, stock, (columns, amount), (bought, -size))
            m.row(None, 0, (bought, 1), (buy, -most))
            if strong:  # one meal that exceeds the stock alone is enough to buy
                alone = columns[amount > stock]
                for i in np.unique(slot[alone]):
                    m.row(None, 0, (alone[slot[alone] == i], 1), (buy, -1))
        for e in inst['expiry']:
            stock = inst['stock'][e['ingredient']]
            lost = m.columns(e['weight'], INF, False)
            columns, amount = uses.get(e['ingredient'], (np.array([], int), np.array([])))
            mask = day[columns] <= e['day']
            m.row(stock, None, (columns[mask], amount[mask]), (lost, 1))
    return m, slot, recipe, portion


def solve(inst, time_limit, seed=0, threads=1, explain=False, strong=False, perturb=0.0, start=None, target=None,
          options=(), on_menu=None):
    start = time.perf_counter() if start is None else start
    m, slot, recipe, portion = build(inst, explain, strong, perturb, seed)
    highs = highspy.Highs()
    highs.setOptionValue('output_flag', False)
    size = m.load(highs)
    built = time.perf_counter() - start
    for name, value in {'threads': threads, 'random_seed': seed, 'mip_rel_gap': 0.0, 'mip_abs_gap': 0.5,
                        'time_limit': max(0.1, time_limit - built), **dict(options)}.items():
        assert highs.setOptionValue(name, value) == highspy.HighsStatus.kOk, name
    if target is not None:
        highs.setOptionValue('objective_target', float(target))

    def menu_of(values):
        menu = [None] * len(inst['slots'])
        for j in np.flatnonzero(np.asarray(values)[:len(slot)] > 0.5):
            menu[slot[j]] = [int(recipe[j]), int(portion[j])]
        return menu

    if on_menu:
        highs.cbMipImprovingSolution.subscribe(
            lambda e: on_menu(time.perf_counter() - start, menu_of(e.data_out.mip_solution)))
    highs.run()
    info, status = highs.getInfo(), highs.getModelStatus()
    result = {'solver': 'highs', 'build_s': round(built, 3), 'size': size}
    if status == highspy.HighsModelStatus.kInfeasible:
        return {**result, 'status': 'INFEASIBLE'}
    if info.primal_solution_status != highspy.SolutionStatus.kSolutionStatusFeasible:
        return {**result, 'status': 'UNKNOWN', 'bound': _finite(info.mip_dual_bound)}
    menu = menu_of(highs.getSolution().col_value)
    optimal = status == highspy.HighsModelStatus.kOptimal
    sign = -1 if explain else 1
    return {**result, 'status': 'OPTIMAL' if optimal else 'FEASIBLE', 'menu': menu,
            'claimed': sign * round(info.objective_function_value), 'bound': _finite(info.mip_dual_bound * sign),
            'nodes': info.mip_node_count}


def emit(t, menu):
    print(json.dumps({'t': round(t, 3), 'menu': menu}), flush=True)


def _finite(value):
    return value if abs(value) < 1e20 else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('instance')
    parser.add_argument('--time', type=float, default=10)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--threads', type=int, default=1)
    parser.add_argument('--explain', action='store_true')
    parser.add_argument('--strong', action='store_true', help='tighter shopping constraints, more rows')
    parser.add_argument('--perturb', type=float, default=0, help='random costs, relative to the scale of the weights')
    parser.add_argument('--sample', type=int, help='random recipes kept per slot')
    parser.add_argument('--lns', action='store_true', help='large neighbourhood search, see highs_lns.py')
    parser.add_argument('--pool', type=int, default=20, help='recipes drawn per free slot by --lns')
    parser.add_argument('--option', action='append', default=[], help='HiGHS option, name=value')
    args = parser.parse_args()
    options = {k: json.loads(v) for k, v in (o.split('=') for o in args.option)}
    with open(args.instance) as file:
        inst = json.load(file)
    if args.sample:
        inst = subsample(inst, args.sample, args.seed)
    if args.lns:
        from highs_lns import search
        print(json.dumps(search(inst, args.time, args.seed, START, emit, args.pool)))
        return
    result = solve(inst, args.time, args.seed, args.threads, args.explain, args.strong, args.perturb, START,
                   options=options, on_menu=emit)
    result['wall_s'] = round(time.perf_counter() - START, 3)
    result['memory_mb'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    print(json.dumps(result))


if __name__ == '__main__':
    main()
