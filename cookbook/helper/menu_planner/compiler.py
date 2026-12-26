from dataclasses import dataclass, field

from cookbook.helper.menu_planner.contract import SCHEMA_VERSION

SCALE = 10
GAMMA_MAX = 100000
# average relative deviation per soft range below which the solver may stop searching
STOP_TOLERANCE = 0.01


@dataclass
class Compiled:
    instance: dict | None
    diagnostics: list = field(default_factory=list)
    recipe_ids: list = field(default_factory=list)
    slot_keys: dict = field(default_factory=dict)
    range_meta: dict = field(default_factory=dict)
    property_type_ids: list = field(default_factory=list)


def _scaled(value):
    return None if value is None else round(float(value) * SCALE)


def _portion_value(problem, recipe_id, property_type_id):
    values = problem.recipe_values.get(recipe_id)
    if values is None or property_type_id is None:
        return 0.0
    return float(values.get(property_type_id, 0.0))


def _domain(problem, slot):
    return sorted(r for r in slot.allowed if problem.recipe_values.get(r) is not None)


def _gammas(soft_ranges, nutrient_max, max_int):
    """Largest scale Γ whose weighted deviation bound fits in max_int, with the resulting weights (cp model §3.4)."""
    gamma_scale = GAMMA_MAX
    while gamma_scale >= 1:
        gammas = {}
        total = 0
        for rng in soft_ranges:
            sigma = max(1, *(abs(v) for v in (rng['lo'], rng['hi']) if v is not None))
            gamma = max(1, round(gamma_scale * rng['user_weight'] / sigma))
            deviation = max([nutrient_max[rng['nutrient']]] + [abs(v) for v in (rng['lo'], rng['hi']) if v is not None])
            gammas[rng['id']] = gamma
            total += gamma * deviation
        if total <= max_int:
            return gamma_scale, gammas
        gamma_scale //= 10
    return None, None


def compile_problem(problem):
    """Turn the Django-side problem into a solver instance (contract §4) and the mapping back to Tandoor objects."""
    if not problem.slots:
        return Compiled(instance=None, diagnostics=[{'kind': 'no_slots'}])

    free = [s for s in problem.slots if not s.fixed]
    diagnostics = [{'kind': 'empty_domain', 'slot': s.key} for s in free if not _domain(problem, s)]
    if diagnostics:
        return Compiled(instance=None, diagnostics=diagnostics)

    nutrient_ids = list(problem.property_type_ids) or [None]
    recipe_ids = sorted({r for s in free for r in _domain(problem, s)} | {s.recipe_id for s in problem.slots if s.fixed})
    index = {recipe_id: i for i, recipe_id in enumerate(recipe_ids)}

    tables = {}
    table_of = {}
    for slot in problem.slots:
        servings = float(slot.servings)
        if servings not in tables:
            values = [[round(SCALE * servings * _portion_value(problem, r, pt)) for r in recipe_ids]
                      for pt in nutrient_ids]
            tables[servings] = {'id': f't{len(tables)}', 'values': values}
        table_of[slot.key] = tables[servings]['id']
    table_values = {t['id']: t['values'] for t in tables.values()}

    nutrient_max = [0] * len(nutrient_ids)
    for slot in problem.slots:
        for p, row in enumerate(table_values[table_of[slot.key]]):
            nutrient_max[p] += max(row) if row else 0

    solver_slots = []
    slot_keys = {}
    key_to_sid = {}
    for n, slot in enumerate(problem.slots):
        sid = f's{n}'
        slot_keys[sid] = slot.key
        key_to_sid[slot.key] = sid
        entry = {'id': sid, 'day': slot.day, 'table': table_of[slot.key]}
        if slot.fixed:
            entry['fixed'] = index[slot.recipe_id]
        else:
            entry['domain'] = [index[r] for r in _domain(problem, slot)]
        solver_slots.append(entry)

    ranges = []
    for target in problem.targets:
        if target.property_type_id not in nutrient_ids:
            continue
        p = nutrient_ids.index(target.property_type_id)
        days = range(problem.horizon_days) if target.period == 'day' else [None]
        for day in days:
            range_id = f'{target.id}:d{day}' if day is not None else f'{target.id}:plan'
            ranges.append({
                'id': range_id,
                'nutrient': p,
                'scope': {'kind': 'day', 'day': day} if day is not None else {'kind': 'plan'},
                'lo': _scaled(target.lo),
                'hi': _scaled(target.hi),
                'hard': target.hard,
                'user_weight': target.weight,
                'target': target.id,
                'property_type_id': target.property_type_id,
            })

    soft_ranges = [r for r in ranges if not r['hard']]
    gamma_scale, gammas = _gammas(soft_ranges, nutrient_max, problem.max_int)
    if gammas is None:
        return Compiled(instance=None, diagnostics=[{'kind': 'int_overflow'}])

    range_meta = {}
    solver_ranges = []
    for rng_ in ranges:
        range_meta[rng_['id']] = {'target': rng_['target'], 'property_type_id': rng_['property_type_id'],
                                  'day': rng_['scope'].get('day'), 'hard': rng_['hard']}
        solver_ranges.append({'id': rng_['id'], 'nutrient': rng_['nutrient'], 'scope': rng_['scope'],
                              'lo': rng_['lo'], 'hi': rng_['hi'],
                              'weight': None if rng_['hard'] else gammas[rng_['id']]})

    constraints = [{'kind': 'max_repeat', 'max': problem.max_repeat}]
    if problem.min_gap is not None:
        constraints.append({'kind': 'min_gap', 'days': problem.min_gap})
    for count in problem.counts:
        slot_sids = [key_to_sid[k] for k in count.slot_keys if k in key_to_sid]
        recipes = sorted(index[r] for r in count.recipe_ids if r in index)
        if not slot_sids or not recipes:
            if count.lo:
                diagnostics.append({'kind': 'count', 'constraint': count.id})
            continue
        constraints.append({'kind': 'count', 'id': count.id, 'slots': slot_sids, 'recipes': recipes,
                            'min': count.lo, 'max': count.hi})
    if diagnostics:
        return Compiled(instance=None, diagnostics=diagnostics)

    instance = {
        'schema_version': SCHEMA_VERSION,
        'request_id': problem.request_id,
        'limits': {'time_limit_ms': problem.time_limit_ms, 'threads': 1, 'seed': problem.seed,
                   'max_int': problem.max_int},
        'horizon_days': problem.horizon_days,
        'nutrients': [{'label': f'property:{pt}' if pt is not None else 'none'} for pt in nutrient_ids],
        'tables': [{'id': t['id'], 'values': t['values']} for t in tables.values()],
        'slots': solver_slots,
        'day_offsets': [[0] * len(nutrient_ids) for _ in range(problem.horizon_days)],
        'ranges': solver_ranges,
        'constraints': constraints,
        'objective': {'stop_at': round(STOP_TOLERANCE * gamma_scale * len(soft_ranges))},
    }
    return Compiled(instance=instance, recipe_ids=recipe_ids, slot_keys=slot_keys, range_meta=range_meta,
                    property_type_ids=list(problem.property_type_ids))
