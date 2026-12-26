from collections import Counter

SCHEMA_VERSION = '2.0'
MAX_HORIZON_DAYS = 14

SOLUTION_STATUSES = ('OPTIMAL', 'FEASIBLE', 'INFEASIBLE', 'UNKNOWN', 'ERROR')
ERROR_CODES = ('INVALID_INPUT', 'UNSUPPORTED_VERSION', 'INT_OVERFLOW', 'OUT_OF_MEMORY', 'INTERNAL')
EXPLANATION_KINDS = ('empty_domain', 'all_different_hall', 'count', 'unknown')
CONSTRAINT_KINDS = ('max_repeat', 'min_gap', 'count')

INSTANCE_FIELDS = ['schema_version', 'request_id', 'limits', 'horizon_days', 'nutrients', 'tables', 'slots',
                   'day_offsets', 'ranges', 'constraints', 'objective']
SOLUTION_REQUIRED_FIELDS = ['schema_version', 'request_id', 'status', 'stats']
SOLUTION_OPTIONAL_FIELDS = ['assignments', 'objective', 'deviations', 'proven', 'lower_bound', 'explanation', 'error']
FEASIBLE_STATUSES = ('OPTIMAL', 'FEASIBLE')
FEASIBLE_FIELDS = {'assignments', 'objective', 'deviations', 'proven', 'lower_bound'}
STATUS_FIELDS = {
    'OPTIMAL': FEASIBLE_FIELDS,
    'FEASIBLE': FEASIBLE_FIELDS,
    'INFEASIBLE': {'explanation'},
    'UNKNOWN': set(),
    'ERROR': {'error'},
}


class ContractError(ValueError):
    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = message


def _fail(path, message, code='INVALID_INPUT'):
    raise ContractError(code, f'{path}: {message}')


def _as_dict(value, path):
    if not isinstance(value, dict):
        _fail(path, 'expected an object')
    return value


def _check_keys(obj, path, required, optional=()):
    _as_dict(obj, path)
    missing = [k for k in required if k not in obj]
    if missing:
        _fail(path, f'missing field(s): {", ".join(missing)}')
    unknown = [k for k in obj if k not in required and k not in optional]
    if unknown:
        _fail(path, f'unknown field(s): {", ".join(unknown)}')


def _int(value, path, minimum=None, maximum=None, nullable=False):
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, 'expected an integer')
    if minimum is not None and value < minimum:
        _fail(path, f'must be >= {minimum}')
    if maximum is not None and value > maximum:
        _fail(path, f'must be <= {maximum}')
    return value


def _str(value, path):
    if not isinstance(value, str) or not value:
        _fail(path, 'expected a non-empty string')
    return value


def _list(value, path, minimum=0):
    if not isinstance(value, list):
        _fail(path, 'expected an array')
    if len(value) < minimum:
        _fail(path, f'expected at least {minimum} item(s)')
    return value


def _unique(values, path):
    seen = set()
    for value in values:
        if value in seen:
            _fail(path, f'duplicate id {value!r}')
        seen.add(value)


def _check_scope(scope, path, horizon):
    _as_dict(scope, path)
    if scope.get('kind') == 'day':
        _check_keys(scope, path, ['kind', 'day'])
        _int(scope['day'], f'{path}.day', 0, horizon - 1)
    elif scope.get('kind') == 'plan':
        _check_keys(scope, path, ['kind'])
    else:
        _fail(f'{path}.kind', 'expected "day" or "plan"')


def validate_instance(data):
    """Validate an instance against the 2.0 contract and return it unchanged."""
    _check_keys(data, 'instance', INSTANCE_FIELDS)
    if data['schema_version'] != SCHEMA_VERSION:
        _fail('schema_version', f'unsupported version {data["schema_version"]!r}', 'UNSUPPORTED_VERSION')
    _str(data['request_id'], 'request_id')

    limits = data['limits']
    _check_keys(limits, 'limits', ['time_limit_ms', 'threads', 'seed', 'max_int'])
    _int(limits['time_limit_ms'], 'limits.time_limit_ms', minimum=1)
    _int(limits['threads'], 'limits.threads', minimum=1)
    _int(limits['seed'], 'limits.seed')
    max_int = _int(limits['max_int'], 'limits.max_int', minimum=1)

    horizon = _int(data['horizon_days'], 'horizon_days', 1, MAX_HORIZON_DAYS)

    nutrients = _list(data['nutrients'], 'nutrients', minimum=1)
    for i, nutrient in enumerate(nutrients):
        _check_keys(nutrient, f'nutrients[{i}]', [], ['label'])
        if 'label' in nutrient:
            _str(nutrient['label'], f'nutrients[{i}].label')
    nutrient_count = len(nutrients)

    tables = _list(data['tables'], 'tables', minimum=1)
    table_ids = []
    universe = None
    for i, table in enumerate(tables):
        path = f'tables[{i}]'
        _check_keys(table, path, ['id', 'values'])
        table_ids.append(_str(table['id'], f'{path}.id'))
        rows = _list(table['values'], f'{path}.values')
        if len(rows) != nutrient_count:
            _fail(f'{path}.values', f'expected {nutrient_count} row(s), one per nutrient')
        for p, row in enumerate(rows):
            _list(row, f'{path}.values[{p}]')
            if universe is None:
                universe = len(row)
            if len(row) != universe:
                _fail(f'{path}.values[{p}]', f'expected {universe} entries (universe size)')
            for r, value in enumerate(row):
                _int(value, f'{path}.values[{p}][{r}]', 0, max_int)
    _unique(table_ids, 'tables')
    if universe == 0:
        _fail('tables', 'universe is empty')

    slots = _list(data['slots'], 'slots', minimum=1)
    slot_ids = []
    for i, slot in enumerate(slots):
        path = f'slots[{i}]'
        is_fixed = isinstance(slot, dict) and 'fixed' in slot
        if is_fixed:
            _check_keys(slot, path, ['id', 'day', 'table', 'fixed'])
        else:
            _check_keys(slot, path, ['id', 'day', 'table', 'domain'])
        slot_ids.append(_str(slot['id'], f'{path}.id'))
        _int(slot['day'], f'{path}.day', 0, horizon - 1)
        if slot['table'] not in table_ids:
            _fail(f'{path}.table', f'unknown table {slot["table"]!r}')
        if is_fixed:
            _int(slot['fixed'], f'{path}.fixed', 0, universe - 1)
            continue
        domain = _list(slot['domain'], f'{path}.domain', minimum=1)
        previous = -1
        for k, recipe in enumerate(domain):
            _int(recipe, f'{path}.domain[{k}]', 0, universe - 1)
            if recipe <= previous:
                _fail(f'{path}.domain', 'must be sorted, without duplicates')
            previous = recipe
    _unique(slot_ids, 'slots')

    offsets = _list(data['day_offsets'], 'day_offsets')
    if len(offsets) != horizon:
        _fail('day_offsets', f'expected {horizon} row(s), one per day')
    for d, row in enumerate(offsets):
        _list(row, f'day_offsets[{d}]')
        if len(row) != nutrient_count:
            _fail(f'day_offsets[{d}]', f'expected {nutrient_count} value(s), one per nutrient')
        for p, value in enumerate(row):
            _int(value, f'day_offsets[{d}][{p}]', 0, max_int)

    ranges = _list(data['ranges'], 'ranges')
    range_ids = []
    for i, nutrition_range in enumerate(ranges):
        path = f'ranges[{i}]'
        _check_keys(nutrition_range, path, ['id', 'nutrient', 'scope', 'lo', 'hi', 'weight'])
        range_ids.append(_str(nutrition_range['id'], f'{path}.id'))
        _int(nutrition_range['nutrient'], f'{path}.nutrient', 0, nutrient_count - 1)
        _check_scope(nutrition_range['scope'], f'{path}.scope', horizon)
        lo = _int(nutrition_range['lo'], f'{path}.lo', nullable=True)
        hi = _int(nutrition_range['hi'], f'{path}.hi', nullable=True)
        if lo is None and hi is None:
            _fail(path, 'at least one of lo or hi is required')
        _int(nutrition_range['weight'], f'{path}.weight', 1, nullable=True)
    _unique(range_ids, 'ranges')

    constraints = _list(data['constraints'], 'constraints')
    for i, constraint in enumerate(constraints):
        path = f'constraints[{i}]'
        kind = constraint.get('kind') if isinstance(constraint, dict) else None
        if kind == 'max_repeat':
            _check_keys(constraint, path, ['kind', 'max'])
            _int(constraint['max'], f'{path}.max', minimum=1)
        elif kind == 'min_gap':
            _check_keys(constraint, path, ['kind', 'days'])
            _int(constraint['days'], f'{path}.days', minimum=2)
        elif kind == 'count':
            _check_keys(constraint, path, ['kind', 'id', 'slots', 'recipes', 'min', 'max'])
            _str(constraint['id'], f'{path}.id')
            for slot_id in _list(constraint['slots'], f'{path}.slots', minimum=1):
                if slot_id not in slot_ids:
                    _fail(f'{path}.slots', f'unknown slot {slot_id!r}')
            for recipe in _list(constraint['recipes'], f'{path}.recipes', minimum=1):
                _int(recipe, f'{path}.recipes', 0, universe - 1)
            lo = _int(constraint['min'], f'{path}.min', minimum=0, nullable=True)
            hi = _int(constraint['max'], f'{path}.max', minimum=0, nullable=True)
            if lo is None and hi is None:
                _fail(path, 'at least one of min or max is required')
        else:
            _fail(f'{path}.kind', f'expected one of {", ".join(CONSTRAINT_KINDS)}')

    objective = data['objective']
    _check_keys(objective, 'objective', ['stop_at'])
    _int(objective['stop_at'], 'objective.stop_at', 0, max_int)

    return data


def _validate_stats(stats):
    _check_keys(stats, 'stats', ['solver', 'solver_version', 'wall_time_ms', 'solutions_found', 'threads', 'seed'])
    _str(stats['solver'], 'stats.solver')
    _str(stats['solver_version'], 'stats.solver_version')
    _int(stats['wall_time_ms'], 'stats.wall_time_ms', minimum=0)
    _int(stats['solutions_found'], 'stats.solutions_found', minimum=0)
    _int(stats['threads'], 'stats.threads', minimum=1)
    _int(stats['seed'], 'stats.seed')


def _validate_assignments(assignments, instance):
    slots = {slot['id']: slot for slot in instance['slots']}
    universe = len(instance['tables'][0]['values'][0])
    seen = set()
    for i, item in enumerate(_list(assignments, 'assignments')):
        path = f'assignments[{i}]'
        _check_keys(item, path, ['slot', 'recipe'])
        slot_id = item['slot']
        if slot_id not in slots:
            _fail(f'{path}.slot', f'unknown slot {slot_id!r}')
        if slot_id in seen:
            _fail(f'{path}.slot', f'slot {slot_id!r} assigned twice')
        seen.add(slot_id)
        recipe = _int(item['recipe'], f'{path}.recipe', 0, universe - 1)
        slot = slots[slot_id]
        if 'fixed' in slot:
            if recipe != slot['fixed']:
                _fail(f'{path}.recipe', f'fixed slot {slot_id!r} must keep recipe {slot["fixed"]}', 'INTERNAL')
        elif recipe not in slot['domain']:
            _fail(f'{path}.recipe', f'recipe {recipe} is outside the domain of slot {slot_id!r}', 'INTERNAL')
    if seen != set(slots):
        _fail('assignments', 'every slot must be assigned exactly once', 'INTERNAL')


def _validate_explanation(explanation):
    _check_keys(explanation, 'explanation', ['kind'], ['slots', 'ranges', 'constraints'])
    if explanation['kind'] not in EXPLANATION_KINDS:
        _fail('explanation.kind', f'expected one of {", ".join(EXPLANATION_KINDS)}')


def validate_solution(data, instance):
    """Validate a solution structure and its assignments against the instance."""
    _check_keys(data, 'solution', SOLUTION_REQUIRED_FIELDS, SOLUTION_OPTIONAL_FIELDS)
    if data['schema_version'] != SCHEMA_VERSION:
        _fail('schema_version', f'unsupported version {data["schema_version"]!r}', 'UNSUPPORTED_VERSION')
    if data['request_id'] != instance['request_id']:
        _fail('request_id', 'does not match the instance', 'INTERNAL')
    status = data['status']
    if status not in SOLUTION_STATUSES:
        _fail('status', f'expected one of {", ".join(SOLUTION_STATUSES)}', 'INTERNAL')

    present = {k for k in SOLUTION_OPTIONAL_FIELDS if k in data}
    if status in FEASIBLE_STATUSES:
        missing = {'assignments', 'objective', 'deviations', 'proven'} - present
        if missing:
            _fail('solution', f'status {status} requires {", ".join(sorted(missing))}', 'INTERNAL')
    if status == 'ERROR' and 'error' not in present:
        _fail('solution', 'status ERROR requires an error object', 'INTERNAL')
    extra = present - STATUS_FIELDS[status]
    if extra:
        _fail('solution', f'status {status} must not contain {", ".join(sorted(extra))}', 'INTERNAL')

    _validate_stats(data['stats'])
    if 'assignments' in data:
        _validate_assignments(data['assignments'], instance)
    if 'objective' in data:
        objective = _as_dict(data['objective'], 'objective')
        _check_keys(objective, 'objective', ['nutrition'])
        _int(objective['nutrition'], 'objective.nutrition', minimum=0)
    if 'deviations' in data:
        for i, deviation in enumerate(_list(data['deviations'], 'deviations')):
            path = f'deviations[{i}]'
            _check_keys(deviation, path, ['range', 'under', 'over'])
            _str(deviation['range'], f'{path}.range')
            _int(deviation['under'], f'{path}.under', minimum=0)
            _int(deviation['over'], f'{path}.over', minimum=0)
    if 'proven' in data:
        proven = _as_dict(data['proven'], 'proven')
        _check_keys(proven, 'proven', ['nutrition'])
    if 'lower_bound' in data:
        lower_bound = _as_dict(data['lower_bound'], 'lower_bound')
        _check_keys(lower_bound, 'lower_bound', ['nutrition'])
        _int(lower_bound['nutrition'], 'lower_bound.nutrition', minimum=0)
    if 'explanation' in data:
        _validate_explanation(data['explanation'])
    if 'error' in data:
        error = _as_dict(data['error'], 'error')
        _check_keys(error, 'error', ['code', 'message'])
        if error['code'] not in ERROR_CODES:
            _fail('error.code', f'expected one of {", ".join(ERROR_CODES)}')
        _str(error['message'], 'error.message')
    return data


def evaluate(instance, assignments):
    """Recompute daily and period totals, range deviations and the objective value (§4.2 of the contract)."""
    nutrient_count = len(instance['nutrients'])
    horizon = instance['horizon_days']
    recipe_of = {item['slot']: item['recipe'] for item in assignments}
    tables = {table['id']: table['values'] for table in instance['tables']}

    days = [list(row) for row in instance['day_offsets']]
    for slot in instance['slots']:
        recipe = recipe_of[slot['id']]
        values = tables[slot['table']]
        for p in range(nutrient_count):
            days[slot['day']][p] += values[p][recipe]
    plan = [sum(days[d][p] for d in range(horizon)) for p in range(nutrient_count)]

    deviations = []
    hard_violations = []
    nutrition = 0
    for nutrition_range in instance['ranges']:
        scope = nutrition_range['scope']
        total = days[scope['day']][nutrition_range['nutrient']] if scope['kind'] == 'day' \
            else plan[nutrition_range['nutrient']]
        lo, hi = nutrition_range['lo'], nutrition_range['hi']
        under = max(0, lo - total) if lo is not None else 0
        over = max(0, total - hi) if hi is not None else 0
        if nutrition_range['weight'] is None:
            if under or over:
                hard_violations.append(nutrition_range['id'])
            continue
        deviations.append({'range': nutrition_range['id'], 'under': under, 'over': over})
        nutrition += nutrition_range['weight'] * (under + over)

    return {
        'days': days,
        'plan': plan,
        'deviations': deviations,
        'hard_violations': hard_violations,
        'objective': {'nutrition': nutrition},
    }


def _variety_violations(instance, recipe_of):
    violations = []
    slots = instance['slots']
    horizon = instance['horizon_days']
    recipes = list(recipe_of.values())
    for constraint in instance['constraints']:
        kind = constraint['kind']
        if kind == 'max_repeat':
            for recipe, count in Counter(recipes).items():
                if count > constraint['max']:
                    violations.append(f'max_repeat: recipe {recipe} used {count} times')
        elif kind == 'min_gap':
            days = constraint['days']
            for start in range(max(0, horizon - days) + 1):
                window = [recipe_of[slot['id']] for slot in slots if start <= slot['day'] < start + days]
                for recipe, count in Counter(window).items():
                    if count > 1:
                        violations.append(f'min_gap: recipe {recipe} repeats in window starting day {start}')
        elif kind == 'count':
            allowed = set(constraint['recipes'])
            matches = sum(1 for slot_id in constraint['slots'] if recipe_of[slot_id] in allowed)
            if constraint['min'] is not None and matches < constraint['min']:
                violations.append(f'count: {constraint["id"]} has {matches} matches')
            if constraint['max'] is not None and matches > constraint['max']:
                violations.append(f'count: {constraint["id"]} has {matches} matches')
    return violations


def verify_solution(instance, solution):
    """Check a solution against the instance (§7 of the contract). Returns the recomputed evaluation, or None."""
    validate_solution(solution, instance)
    if solution['status'] not in FEASIBLE_STATUSES:
        return None

    recipe_of = {item['slot']: item['recipe'] for item in solution['assignments']}
    evaluation = evaluate(instance, solution['assignments'])
    violations = [f'hard range {range_id}' for range_id in evaluation['hard_violations']]
    violations += _variety_violations(instance, recipe_of)
    if violations:
        _fail('solution', '; '.join(violations), 'INTERNAL')

    reported = {d['range']: (d['under'], d['over']) for d in solution['deviations']}
    expected = {d['range']: (d['under'], d['over']) for d in evaluation['deviations']}
    if reported != expected:
        _fail('deviations', 'do not match the recomputed deviations', 'INTERNAL')
    if solution['objective'] != evaluation['objective']:
        _fail('objective', 'does not match the recomputed objective', 'INTERNAL')
    return evaluation
