"""Full menu instances: format, generator, independent evaluation and brute force.

Everything is an integer, shared by all solvers (see docs/modele_solveur.typ for the notations):
- portions are in tenths of a serving, nutrition[p][r] in tenths of a unit per serving,
  so T[p][r, q] = (nutrition[p][r] * q + 5) // 10 is in tenths of a unit;
- costs are in cents per serving, multiplied by q (thousandths of EUR);
- usage[r] = [[ingredient, grams per serving]], multiplied by q (tenths of a gram), like stocks and packages.
A slot is an assignment (recipe, index of the portion).
"""
import copy
import itertools
import json
import os
import random
from pathlib import Path

CACHE = Path(os.getenv('MENU_BENCH_CACHE', Path.home() / '.cache/menu-bench'))
MAX_INT = 2**31 - 2
FAMILIES = ('portions', 'budget', 'taste', 'shopping', 'expiry', 'min_gap', 'counts', 'plan_ranges')


def nutrition(inst, p, r, q):
    return (inst['nutrition'][p][r] * inst['portions'][q] + 5) // 10


def in_window(inst):
    """Slots of every sliding window of min_gap days."""
    gap = inst['min_gap']
    if not gap:
        return []
    return [[i for i, s in enumerate(inst['slots']) if a <= s['day'] < a + gap]
            for a in range(max(0, inst['horizon'] - gap) + 1)]


def relaxable(inst):
    """Hard constraints an explanation may drop, with their priority."""
    found = [(f"range:{i}", r['priority']) for i, r in enumerate(inst['ranges']) if r['weight'] is None]
    found += [(f'count:{i}', c['priority']) for i, c in enumerate(inst['counts'])]
    found.append(('max_repeat', 5))
    if inst['min_gap']:
        found.append(('min_gap', 2))
    if inst['budget'] and inst['budget']['weight'] is None:
        found.append(('budget', 4))
    return found


def evaluate(inst, menu):
    """Recompute everything from the assignment only: (objective parts, violated hard constraints)."""
    slots, portions = inst['slots'], inst['portions']
    violated = []
    for s, (r, q) in zip(slots, menu, strict=True):
        if r not in s['domain'] or q not in s['portions']:
            violated.append('domain')
    parts = dict.fromkeys(('nutrition', 'budget', 'taste', 'shopping', 'expiry'), 0)
    for i, rng in enumerate(inst['ranges']):
        total = sum(nutrition(inst, rng['nutrient'], r, q) for s, (r, q) in zip(slots, menu) if s['day'] in rng['days'])
        gap = max(0, (rng['lo'] or 0) - total) + (0 if rng['hi'] is None else max(0, total - rng['hi']))
        if rng['weight'] is None:
            violated += [f'range:{i}'] if gap else []
        else:
            parts['nutrition'] += rng['weight'] * gap
    recipes = [r for r, _ in menu]
    if any(recipes.count(r) > inst['max_repeat'] for r in set(recipes)):
        violated.append('max_repeat')
    if any(len({recipes[i] for i in w}) < len(w) for w in in_window(inst)):
        violated.append('min_gap')
    for i, c in enumerate(inst['counts']):
        if not c['lo'] <= sum(recipes[s] in c['recipes'] for s in c['slots']) <= c['hi']:
            violated.append(f'count:{i}')
    if inst['budget']:
        excess = max(0, sum(inst['cost'][r] * portions[q] for r, q in menu) - inst['budget']['max'])
        if inst['budget']['weight'] is None:
            violated += ['budget'] if excess else []
        else:
            parts['budget'] = inst['budget']['weight'] * excess
    if inst['taste']:
        parts['taste'] = inst['taste']['weight'] * sum(
            inst['taste']['cost'][r] for s, (r, _) in zip(slots, menu) if not s['fixed'])
    used = {}
    for s, (r, q) in zip(slots, menu):
        for k, grams in inst['usage'][r]:
            used.setdefault(k, []).append((s['day'], grams * portions[q]))
    if inst['shopping']:
        for k, uses in used.items():
            missing = sum(a for _, a in uses) - inst['stock'][k]
            if missing > 0:
                parts['shopping'] += inst['shopping']['item'] + inst['shopping']['package'] * -(-missing // inst['package'][k])
    for e in inst['expiry']:
        eaten = sum(a for d, a in used.get(e['ingredient'], []) if d <= e['day'])
        parts['expiry'] += e['weight'] * max(0, inst['stock'][e['ingredient']] - eaten)
    return parts, violated


def objective(inst, menu):
    parts, violated = evaluate(inst, menu)
    return None if violated else sum(parts.values())


def good_enough(inst, menu, tolerance):
    """Stop rule of the application: average relative deviation of the soft nutrition ranges."""
    parts, violated = evaluate(inst, menu)
    soft = sum(r['weight'] is not None for r in inst['ranges'])
    return not violated and parts['nutrition'] <= tolerance * inst['gamma'] * soft


def kept_priority(inst, menu):
    _, violated = evaluate(inst, menu)
    return None if 'domain' in violated else sum(p for c, p in relaxable(inst) if c not in violated)


def brute_force(inst, explain=False):
    """Best value by enumeration: minimum objective (None if infeasible) or maximum kept priority."""
    menus = itertools.product(*(list(itertools.product(s['domain'], s['portions'])) for s in inst['slots']))
    if explain:
        return max(kept_priority(inst, m) for m in menus)
    return min((v for m in menus if (v := objective(inst, m)) is not None), default=None)


def set_weights(inst, omega):
    """Integer weights: Γ·ω/σ, with the largest power of ten Γ keeping the objective within 32 bits."""
    slots = inst['slots']
    q_max = max(inst['portions'])
    top = [sum(max(nutrition(inst, p, r, s['portions'][-1]) for r in s['domain']) for s in slots)
           for p in range(len(inst['nutrition']))]
    max_foods = max((len(u) for u in inst['usage']), default=0) * len(slots)
    grams = max((g for u in inst['usage'] for _, g in u), default=0)
    gamma = 10**6
    while True:
        gamma //= 10
        bound = 0

        def weight(name, sigma, deviation):
            nonlocal bound
            w = max(1, round(gamma * omega.get(name, 1) / max(1, sigma)))
            bound += w * deviation
            return w

        for rng in inst['ranges']:
            if rng['weight'] is not None:
                limit = max(rng['lo'] or 0, rng['hi'] or 0)
                rng['weight'] = weight('nutrition', limit, max(limit, top[rng['nutrient']]))
        if inst['budget'] and inst['budget']['weight'] is not None:
            inst['budget']['weight'] = weight('budget', inst['budget']['max'], max(inst['cost']) * q_max * len(slots))
        if inst['taste']:
            free = sum(not s['fixed'] for s in slots)
            inst['taste']['weight'] = weight('taste', 100 * free, 100 * free)
        if inst['shopping']:
            packages = sum(-(-grams * q_max // min(inst['package'])) for _ in range(max_foods))
            inst['shopping']['item'] = weight('item', max_foods, max_foods)
            inst['shopping']['package'] = weight('package', max_foods, min(packages, 100 * max_foods))
        for e in inst['expiry']:
            stock = inst['stock'][e['ingredient']]
            e['weight'] = weight('expiry', stock * len(inst['expiry']), stock)
        if bound <= MAX_INT or gamma <= 1000:
            # beyond 32 bits, weights would become meaningless: keep them and let the solvers face it
            inst['gamma'], inst['fits_32_bits'] = gamma, bound <= MAX_INT
            return inst


OMEGA = {'nutrition': 1, 'budget': 5, 'taste': 2, 'item': 2, 'package': 1, 'expiry': 3}
# kcal, protein, fat, carbohydrates, fibre in g, sodium in mg: (lo, hi) for a whole day, share of the day for one meal
DAILY = [(1900, 2300), (75, None), (None, 85), (200, 290), (25, None), (None, 2300)]


def load_pool():
    return json.loads((CACHE / 'pool.json').read_text())


def generate(pool, name, seed, days=7, meals=3, recipes=500, portions=(10, 15, 20), tight=False, infeasible=False,
             max_repeat=2, min_gap=3):
    """Realistic instance: real recipes and prices, drawn stock, expiry dates, ratings and history."""
    rng = random.Random(seed)
    skip = {'desserts', 'drinks', 'alcohol cocktail', 'condiments and sauces', 'biscuits and cookies'}
    mains = [r for r in pool['recipes'] if r['main'] and not skip & set(r['dishes'])]
    breakfasts = [r for r in pool['recipes'] if r['breakfast']]
    n_breakfast = recipes // 6 if meals > 2 else 0
    # beyond the size of the pool, recipes are reused with other nutrition values

    def draw(source, n):
        return [r for _ in range(-(-n // len(source))) for r in rng.sample(source, len(source))][:n]

    chosen = draw(breakfasts, n_breakfast) + draw(mains, recipes - n_breakfast)
    noise = [1.0 if i < len(breakfasts) + len(mains) else rng.uniform(0.8, 1.25) for i in range(recipes)]
    foods = sorted({k for r in chosen for k, _ in r['foods']})
    index = {k: i for i, k in enumerate(foods)}

    last_cooked = [rng.randint(1, 30) if rng.random() < 0.15 else None for _ in chosen]
    slots = []
    for day in range(days):
        for meal in range(meals):
            pool_ids = range(n_breakfast) if meals > 2 and meal == 0 else range(n_breakfast, recipes)
            domain = [r for r in pool_ids if last_cooked[r] is None or day + last_cooked[r] >= 10]
            slots.append({'day': day, 'fixed': False, 'domain': domain, 'portions': list(range(len(portions)))})
    for s in rng.sample(slots, len(slots) // 10):  # meals already planned
        s.update(fixed=True, domain=[rng.choice(s['domain'])], portions=[0])

    share = {1: 0.4, 2: 0.75, 3: 1.0}.get(meals, 1.0)
    ranges = []
    for p, (lo, hi) in enumerate(DAILY):
        width = 0.02 if tight else 0.0
        lo, hi = (None if v is None else v * share * 10 for v in (lo, hi))
        if tight and lo and hi:
            middle = (lo + hi) / 2
            lo, hi = middle * (1 - width), middle * (1 + width)
        lo, hi = (None if v is None else round(v) for v in (lo, hi))
        hard = p == 0 and not tight
        for d in range(days):  # hard energy range twice as wide as the soft one
            ranges.append({'nutrient': p, 'days': [d], 'lo': lo, 'hi': hi, 'weight': 1, 'priority': 1})
        if hard:
            ranges += [{'nutrient': 0, 'days': [d], 'lo': round(lo * 0.7), 'hi': round(hi * 1.4), 'weight': None,
                        'priority': 3} for d in range(days)]
        if p in (0, 1, 5):
            ranges.append({'nutrient': p, 'days': list(range(days)), 'lo': lo and lo * days, 'hi': hi and hi * days,
                           'weight': 1, 'priority': 1})

    names = [pool['foods'][k]['name'] for k in foods]
    fishy = {i for i, n in enumerate(names) if any(w in n for w in ('fish', 'salmon', 'tuna', 'shrimp', 'cod'))}
    meaty = {i for i, n in enumerate(names) if any(w in n for w in ('beef', 'pork', 'lamb', 'bacon', 'steak', 'ham'))}

    def having(group):
        return [i for i, r in enumerate(chosen) if any(index[k] in group for k, _ in r['foods'])]

    everywhere = list(range(len(slots)))
    weeks = max(1, days // 7)
    counts = [{'slots': everywhere, 'recipes': having(fishy), 'lo': 2 * weeks if meals > 1 else weeks,
               'hi': len(slots), 'priority': 2},
              {'slots': everywhere, 'recipes': having(meaty), 'lo': 0, 'hi': 4 * weeks, 'priority': 2}]

    usage = [[[index[k], max(1, round(w))] for k, w in r['foods']] for r in chosen]
    popular = {}
    for u in usage:
        for k, _ in u:
            popular[k] = popular.get(k, 0) + 1
    common = sorted(popular, key=popular.get, reverse=True)
    package = [pool['foods'][k]['package'] * 10 for k in foods]
    stock = [0] * len(foods)
    for k in rng.sample(common[:80], min(40, len(common))):
        stock[k] = round(package[k] * rng.uniform(0.2, 1.5))
    stocked = [k for k in common if stock[k]]
    expiry = [{'ingredient': k, 'day': rng.randrange(days), 'weight': 1} for k in rng.sample(stocked, min(12, len(stocked)))]
    cost = [round(r['cost'] * 100) for r in chosen]
    typical = sorted(cost)[len(cost) // 2] * 15 * len(slots)
    inst = {
        'name': name, 'horizon': days, 'portions': list(portions), 'slots': slots,
        'nutrition': [[round(r['nutrition'][p] * 10 * f) for r, f in zip(chosen, noise)] for p in range(len(DAILY))],
        'ranges': ranges, 'max_repeat': max_repeat, 'min_gap': min_gap, 'counts': counts,
        'cost': cost, 'budget': {'max': round(typical * (0.6 if tight else 0.9)), 'weight': 1},
        'taste': {'cost': [min(100, max(0, round(rng.gauss(45, 22)))) for _ in chosen], 'weight': 1},
        'usage': usage, 'stock': stock, 'package': package, 'shopping': {'item': 1, 'package': 1}, 'expiry': expiry,
    }
    if infeasible:  # rich in protein, for a budget that cannot pay for it
        inst['budget'] = {'max': typical // 12, 'weight': None}
        inst['ranges'] += [{'nutrient': 1, 'days': [d], 'lo': round(900 * share), 'hi': None, 'weight': None, 'priority': 3}
                           for d in range(days)]
    return set_weights(inst, OMEGA)


def without(inst, family):
    """The same instance without one family of constraints (weights unchanged)."""
    inst = copy.deepcopy(inst)
    if family == 'portions':
        for s in inst['slots']:
            s['portions'] = s['portions'][:1] if s['fixed'] else [min(1, len(inst['portions']) - 1)]
    elif family == 'plan_ranges':
        inst['ranges'] = [r for r in inst['ranges'] if len(r['days']) == 1 or r['weight'] is None]
    elif family in ('budget', 'taste', 'shopping'):
        inst[family] = None
    elif family == 'min_gap':
        inst['min_gap'] = None
    elif family in ('expiry', 'counts'):
        inst[family] = []
    return inst


def subsample(inst, size, seed):
    """Keep `size` random recipes per free slot: cheap variety, usable by every solver."""
    rng = random.Random(seed)
    inst = dict(inst, slots=[dict(s, domain=sorted(rng.sample(s['domain'], min(size, len(s['domain'])))))
                             for s in inst['slots']])
    return inst


def random_instance(seed):
    """Tiny instance mixing every constraint, small enough for the brute force."""
    rng = random.Random(seed)
    days, recipes, n_foods, n_q = rng.randint(1, 4), rng.randint(2, 5), rng.randint(1, 4), rng.randint(1, 2)
    slots = []
    for _ in range(rng.randint(1, 4)):
        fixed = rng.random() < 0.2
        slots.append({'day': rng.randrange(days), 'fixed': fixed,
                      'domain': sorted(rng.sample(range(recipes), 1 if fixed else rng.randint(1, recipes))),
                      'portions': [0] if fixed else sorted(rng.sample(range(n_q), rng.randint(1, n_q)))})
    ranges = []
    for p in range(2):
        for scope in [[d] for d in range(days)] + [list(range(days))]:
            if rng.random() < 0.5:
                lo = rng.randint(0, 120)
                hi = lo + rng.randint(0, 40)
                kind = rng.choice(['both', 'lo', 'hi'])
                ranges.append({'nutrient': p, 'days': scope, 'lo': None if kind == 'hi' else lo,
                               'hi': None if kind == 'lo' else hi, 'weight': None if rng.random() < 0.15 else 1,
                               'priority': rng.randint(1, 4)})
    counts = []
    if rng.random() < 0.5:
        lo = rng.randint(0, 2)
        counts.append({'slots': sorted(rng.sample(range(len(slots)), rng.randint(1, len(slots)))),
                       'recipes': sorted(rng.sample(range(recipes), rng.randint(1, recipes))),
                       'lo': lo, 'hi': lo + rng.randint(0, 2), 'priority': rng.randint(1, 4)})
    stock = [rng.choice([0, rng.randint(10, 300)]) for _ in range(n_foods)]
    inst = {
        'name': f'random-{seed}', 'horizon': days, 'portions': [10, 15][:n_q], 'slots': slots,
        'nutrition': [[rng.randint(0, 60) for _ in range(recipes)] for _ in range(2)],
        'ranges': ranges, 'max_repeat': rng.randint(1, 3), 'min_gap': rng.choice([None, 2, 3]), 'counts': counts,
        'cost': [rng.randint(0, 50) for _ in range(recipes)],
        'budget': rng.choice([None, {'max': rng.randint(100, 1500), 'weight': rng.choice([None, 1, 1])}]),
        'taste': rng.choice([None, {'cost': [rng.randint(0, 100) for _ in range(recipes)], 'weight': 1}]),
        'usage': [[[k, rng.randint(1, 20)] for k in sorted(rng.sample(range(n_foods), rng.randint(0, n_foods)))]
                  for _ in range(recipes)],
        'stock': stock, 'package': [rng.randint(20, 200) for _ in range(n_foods)],
        'shopping': rng.choice([None, {'item': 1, 'package': 1}]),
        'expiry': [{'ingredient': k, 'day': rng.randrange(days), 'weight': 1} for k in range(n_foods)
                   if stock[k] and rng.random() < 0.7],
    }
    return set_weights(inst, OMEGA)
