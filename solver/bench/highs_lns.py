"""Large neighbourhood search with HiGHS: same greedy start and same neighbourhoods as the Choco version.

Each step frees a few slots, draws some recipes for them and solves the remaining MILP exactly.
"""
import random
import time

from highs_solver import solve
from instance import evaluate, nutrition, objective, subsample


def greedy(inst, rng, draws=40):
    """Same rule as Guide.java: best of a few random choices, judged on the menu they are heading to."""
    slots, portions = [dict(s) for s in inst['slots']], inst['portions']
    for c in inst['counts']:  # Choco gets this from propagation: reserve slots for the minimum counts
        wanted = set(c['recipes'])
        able = [s for s in c['slots'] if wanted.intersection(slots[s]['domain'])]
        for s in rng.sample(able, min(c['lo'], len(able))):
            slots[s]['domain'] = sorted(wanted.intersection(slots[s]['domain']))
    menu = [None] * len(slots)
    budget, taste, shopping = inst['budget'], inst['taste'], inst['shopping']
    expiry = {}
    for e in inst['expiry']:
        expiry.setdefault(e['ingredient'], []).append(e)

    def bought(k, amount):
        missing = amount - inst['stock'][k]
        return shopping['item'] + shopping['package'] * -(-missing // inst['package'][k]) if missing > 0 else 0

    order = sorted(range(len(slots)), key=lambda s: len(slots[s]['domain']) * len(slots[s]['portions']))
    recipes, used, spent = [], {}, 0
    for step, s in enumerate(order, 1):
        day = slots[s]['day']
        active = []
        for r in inst['ranges']:
            if day in r['days']:
                inside = [i for i, t in enumerate(slots) if t['day'] in r['days']]
                done = sum(nutrition(inst, r['nutrient'], *menu[i]) for i in inside if menu[i])
                part = (1 + sum(menu[i] is not None for i in inside)) / len(inside)
                active.append((r, done, part, r['weight'] or 1e6 / max(1, r['hi'] or r['lo'])))
        near = {menu[i][0] for i, t in enumerate(slots) if menu[i] and inst['min_gap'] and abs(t['day'] - day) < inst['min_gap']}

        def score(r, q):
            value = 0
            for rng_, done, part, weight in active:
                total = (done + nutrition(inst, rng_['nutrient'], r, q)) / part
                gap = max(0, (rng_['lo'] or 0) - total) + (0 if rng_['hi'] is None else max(0, total - rng_['hi']))
                value += weight * gap * part
            if budget:
                part = step / len(slots)
                over = max(0, (spent + inst['cost'][r] * portions[q]) / part - budget['max'])
                value += (budget['weight'] or 1e6 / max(1, budget['max'])) * over * part
            if taste:
                value += taste['weight'] * taste['cost'][r]
            for k, grams in inst['usage'][r]:
                before = used.get(k, 0)
                after = before + grams * portions[q]
                if shopping:
                    value += bought(k, after) - bought(k, before)
                for e in expiry.get(k, []):
                    if day <= e['day']:
                        value -= e['weight'] * min(after - before, max(0, inst['stock'][k] - before))
            return value

        options = [(rng.choice(slots[s]['domain']), rng.choice(slots[s]['portions'])) for _ in range(draws)]
        allowed = [(r, q) for r, q in options if r not in near and recipes.count(r) < inst['max_repeat']] or options
        menu[s] = min(allowed, key=lambda o: score(*o))
        recipes.append(menu[s][0])
        spent += inst['cost'][menu[s][0]] * portions[menu[s][1]]
        for k, grams in inst['usage'][menu[s][0]]:
            used[k] = used.get(k, 0) + grams * portions[menu[s][1]]
    return menu


def search(inst, time_limit, seed, start, on_menu, pool=20):
    rng = random.Random(seed)

    def left():
        return time_limit - (time.perf_counter() - start)

    menu = None
    while menu is None and left() > time_limit / 2:
        found = greedy(inst, rng)
        if not evaluate(inst, found)[1]:
            menu = found
    if menu is None:  # hard constraints the greedy rule keeps missing
        found = solve(subsample(inst, 25, seed), left(), seed, options={'mip_rel_gap': 1.0})
        if 'menu' not in found:
            return {'solver': 'highs-lns', 'status': 'UNKNOWN'}
        menu = found['menu']
    best, steps = objective(inst, menu), 0
    on_menu(time.perf_counter() - start, menu)
    slots = inst['slots']
    while left() > 0.05:
        size, day = rng.randint(2, 5), rng.randrange(inst['horizon'])
        free = set(rng.sample(range(len(slots)), min(size, len(slots))))
        if rng.random() < 0.5:
            free = set(list(free)[:2]) | {s for s, t in enumerate(slots) if t['day'] == day and rng.random() < 0.75}
        part = dict(inst, slots=[
            dict(t, domain=sorted({menu[s][0], *rng.sample(t['domain'], min(pool, len(t['domain'])))})) if s in free
            else dict(t, domain=[menu[s][0]], portions=[menu[s][1]]) for s, t in enumerate(slots)])
        found = solve(part, min(left(), 2), seed, options={'mip_rel_gap': 0.001, 'presolve': 'off'})
        steps += 1
        if 'menu' in found and (value := objective(inst, found['menu'])) is not None and value < best:
            best, menu = value, found['menu']
            on_menu(time.perf_counter() - start, menu)
    return {'solver': 'highs-lns', 'status': 'FEASIBLE', 'claimed': best, 'nodes': steps}
