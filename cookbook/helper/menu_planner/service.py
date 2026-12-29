import datetime
import random
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models.signals import post_save
from django.utils import timezone

from cookbook.helper.menu_planner.backends.base import SolverUnavailable, get_backend
from cookbook.helper.menu_planner.candidates import (
    keyword_matches,
    recipe_nutrition,
    visible_recipes,
)
from cookbook.helper.menu_planner.compiler import SCALE, compile_problem
from cookbook.helper.menu_planner.contract import verify_solution
from cookbook.helper.menu_planner.model import (
    CountTarget,
    NutritionTarget,
    Problem,
    Slot,
)
from cookbook.helper.menu_planner.schema import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_TIME_LIMIT_S,
    MAX_SEED,
)
from cookbook.helper.shopping_helper import RecipeShoppingEditor
from cookbook.models import Keyword, MealPlan, MealType, PropertyType, Recipe

MAX_INT = 2147483647


class PlanningError(Exception):
    def __init__(self, message, http_status=400):
        super().__init__(message)
        self.message = message
        self.http_status = http_status


@dataclass
class Cell:
    key: str
    day: int
    date: datetime.date
    meal_type_id: int
    servings: Decimal
    allowed: set = field(default_factory=set)
    trace: list = field(default_factory=list)
    blocked_by: str | None = None


def _require_ids(queryset, ids, label):
    missing = set(ids) - set(queryset.values_list('id', flat=True))
    if missing:
        raise PlanningError(f'unknown {label}: {", ".join(str(i) for i in sorted(missing))}')


def _applies(scope, cell):
    kind = (scope or {}).get('kind', 'all')
    if kind == 'meal_type':
        return cell.meal_type_id == scope.get('meal_type_id')
    if kind == 'day':
        return cell.date == scope.get('date')
    return True


def _filter_label(constraint):
    scope = constraint.get('scope') or {}
    where = scope.get('kind', 'all')
    return f"{constraint['type']} {constraint['keywords']} ({constraint['mode']}, scope {where})"


def _result(status, request_id, seed, meals=None, totals=None, deviations=None, warnings=None, diagnostics=None,
            objective=None, solver=None):
    return {
        'status': status,
        'request_id': request_id,
        'seed': seed,
        'meals': meals or [],
        'totals': totals or {'days': [], 'plan': {}},
        'deviations': deviations or [],
        'warnings': warnings or [],
        'diagnostics': diagnostics or [],
        'objective': objective,
        'solver': solver,
    }


def plan_menu(request, data, backend=None):
    """Propose a menu for the horizon. Writes nothing."""
    space = request.space
    start, end = data['start_date'], data['end_date']
    horizon = (end - start).days + 1
    dates = [start + datetime.timedelta(days=d) for d in range(horizon)]
    options = data.get('options') or {}
    account_existing = options.get('account_existing_meals', True)
    seed = options.get('seed')
    if seed is None:
        seed = random.randint(0, MAX_SEED)
    time_limit_ms = options.get('time_limit_s', DEFAULT_TIME_LIMIT_S) * 1000
    max_candidates = options.get('max_candidates', DEFAULT_MAX_CANDIDATES)
    constraints = data.get('constraints', [])
    locked = data.get('locked', [])
    request_id = uuid.uuid4().hex
    warnings = []

    meal_type_ids = {s['meal_type_id'] for s in data['slots']} | {m['meal_type_id'] for m in locked}
    _require_ids(MealType.objects.filter(space=space, id__in=meal_type_ids), meal_type_ids, 'meal type')
    keyword_ids = {k for c in constraints if 'keywords' in c for k in c['keywords']}
    _require_ids(Keyword.objects.filter(space=space, id__in=keyword_ids), keyword_ids, 'keyword')
    property_ids = {c['property_type_id'] for c in constraints if c['type'] == 'nutrition'}
    # the category is not checked: the API does not expose it, so it is empty on properties created by users
    _require_ids(PropertyType.objects.filter(space=space, id__in=property_ids), property_ids, 'property type')
    locked_recipe_ids = {m['recipe_id'] for m in locked}
    _require_ids(Recipe.objects.filter(space=space, id__in=locked_recipe_ids), locked_recipe_ids, 'recipe')

    occupied = set()
    fixed = []
    sources = {}
    existing = MealPlan.objects.filter(space=space, from_date__date__gte=start, from_date__date__lte=end)
    for n, plan in enumerate(existing.order_by('from_date', 'id')):
        day = (timezone.localdate(plan.from_date) - start).days
        occupied.add((day, plan.meal_type_id))
        if not account_existing:
            continue
        if plan.recipe_id is None:
            warnings.append(f'{dates[day].isoformat()}: planned meal without recipe counts as 0')
            continue
        key = f'e{n}'
        fixed.append(Slot(key=key, day=day, meal_type_id=plan.meal_type_id, servings=plan.servings,
                          recipe_id=plan.recipe_id))
        sources[key] = 'existing'

    grid = {(d, s['meal_type_id']): s['servings'] for d in range(horizon) for s in data['slots']}
    for n, lock in enumerate(locked):
        day = (lock['date'] - start).days
        if not 0 <= day < horizon:
            raise PlanningError(f'locked meal on {lock["date"]} is outside the period')
        cell = (day, lock['meal_type_id'])
        if cell in occupied:
            raise PlanningError(f'{lock["date"]} is already planned for this meal type')
        occupied.add(cell)
        key = f'l{n}'
        fixed.append(Slot(key=key, day=day, meal_type_id=lock['meal_type_id'],
                          servings=grid.get(cell, Decimal(1)), recipe_id=lock['recipe_id']))
        sources[key] = 'locked'

    cells = [Cell(key=f'f{d}-{mt}', day=d, date=dates[d], meal_type_id=mt, servings=servings)
             for (d, mt), servings in grid.items() if (d, mt) not in occupied]

    base = visible_recipes(request)
    base_ids = set(base.values_list('id', flat=True))
    filters = []
    for constraint in constraints:
        if constraint['type'] in ('keyword_include', 'keyword_exclude'):
            matches = keyword_matches(request, base, constraint['keywords'], constraint['mode'])
            allowed = matches if constraint['type'] == 'keyword_include' else base_ids - matches
            filters.append((constraint, _filter_label(constraint), allowed))

    diagnostics = []
    for cell in cells:
        cell.allowed = set(base_ids)
        cell.trace = [{'filter': 'visible recipes', 'remaining': len(cell.allowed)}]
        for constraint, label, allowed in filters:
            if not _applies(constraint.get('scope'), cell):
                continue
            cell.allowed &= allowed
            cell.trace.append({'filter': label, 'remaining': len(cell.allowed)})
            if not cell.allowed and cell.blocked_by is None:
                cell.blocked_by = label
        if not cell.allowed:
            diagnostics.append({'kind': 'empty_domain', 'date': cell.date.isoformat(),
                                'meal_type_id': cell.meal_type_id, 'blocked_by': cell.blocked_by,
                                'trace': cell.trace})
    if diagnostics:
        return _result('INFEASIBLE', request_id, seed, warnings=warnings, diagnostics=diagnostics)

    union = set().union(*(cell.allowed for cell in cells))
    if len(union) > max_candidates:
        union = set(random.Random(seed).sample(sorted(union), max_candidates))
        warnings.append(f'{len(union)} candidate recipes kept after sampling (seed {seed})')
    for cell in cells:
        cell.allowed &= union

    property_ids = sorted(property_ids)
    needed = union | {slot.recipe_id for slot in fixed}
    recipes = {r.id: r for r in Recipe.objects.filter(space=space, id__in=needed)}
    values = recipe_nutrition(space, list(recipes.values()), property_ids)
    unusable = [r for r in union if values.get(r) is None]
    if unusable:
        warnings.append(f'{len(unusable)} candidate recipes excluded for missing or invalid nutrition values')
    for slot in fixed:
        if values.get(slot.recipe_id) is None:
            warnings.append(f'recipe {recipes[slot.recipe_id].name} has unknown nutrition values and counts as 0')

    slots = fixed + [Slot(key=cell.key, day=cell.day, meal_type_id=cell.meal_type_id, servings=cell.servings,
                          allowed=frozenset(cell.allowed)) for cell in cells]
    for cell in cells:
        sources[cell.key] = 'generated'
    slot_keys = [s.key for s in slots]

    targets = []
    counts = []
    for i, constraint in enumerate(constraints):
        if constraint['type'] == 'nutrition':
            targets.append(NutritionTarget(id=f'n{i}', property_type_id=constraint['property_type_id'],
                                           period=constraint['period'], lo=constraint.get('min'),
                                           hi=constraint.get('max'), weight=constraint['weight'],
                                           hard=constraint['hard']))
        elif constraint['type'] == 'keyword_count':
            matches = frozenset(keyword_matches(request, base, constraint['keywords'], constraint['mode']))
            if constraint['period'] == 'plan':
                groups = [(f'k{i}', slot_keys)]
            else:
                groups = [(f'k{i}:d{d}', [s.key for s in slots if s.day == d]) for d in range(horizon)]
            for count_id, keys in groups:
                counts.append(CountTarget(id=count_id, slot_keys=keys, recipe_ids=matches,
                                          lo=constraint.get('min'), hi=constraint.get('max')))

    max_repeat = next((c['max'] for c in constraints if c['type'] == 'max_repeat'), 1)
    min_gap = next((c['days'] for c in constraints if c['type'] == 'min_gap'), None)
    problem = Problem(request_id=request_id, horizon_days=horizon, property_type_ids=property_ids,
                      recipe_values=values, slots=slots, targets=targets, counts=counts,
                      max_repeat=max_repeat, min_gap=min_gap, seed=seed, time_limit_ms=time_limit_ms,
                      max_int=MAX_INT)
    compiled = compile_problem(problem)
    if compiled.instance is None:
        return _result('INFEASIBLE', request_id, seed, warnings=warnings, diagnostics=compiled.diagnostics)

    backend = backend or get_backend()
    if backend is None:
        raise SolverUnavailable('no solver backend is configured')
    solution = backend.solve(compiled.instance)
    evaluation = verify_solution(compiled.instance, solution)
    solver = solution['stats']
    objective = solution.get('objective')
    if evaluation is None:
        explanation = solution.get('explanation')
        diagnostics = [explanation] if explanation else []
        return _result(solution['status'], request_id, seed, warnings=warnings, diagnostics=diagnostics, solver=solver)

    by_key = {slot.key: slot for slot in slots}
    meals = []
    for item in solution['assignments']:
        key = compiled.slot_keys[item['slot']]
        slot = by_key[key]
        recipe_id = compiled.recipe_ids[item['recipe']]
        meals.append({
            'date': dates[slot.day].isoformat(),
            'meal_type_id': slot.meal_type_id,
            'recipe_id': recipe_id,
            'recipe_name': recipes[recipe_id].name,
            'servings': float(slot.servings),
            'source': sources[key],
        })
    meals.sort(key=lambda m: (m['date'], m['meal_type_id']))

    totals = {'days': [], 'plan': {}}
    if property_ids:
        totals['days'] = [{'date': dates[d].isoformat(),
                           'values': {pt: round(row[p] / SCALE, 4) for p, pt in enumerate(property_ids)}}
                          for d, row in enumerate(evaluation['days'])]
        totals['plan'] = {pt: round(evaluation['plan'][p] / SCALE, 4) for p, pt in enumerate(property_ids)}

    deviations = []
    for deviation in evaluation['deviations']:
        meta = compiled.range_meta[deviation['range']]
        day = meta['day']
        deviations.append({
            'target': meta['target'],
            'property_type_id': meta['property_type_id'],
            'period': 'day' if day is not None else 'plan',
            'date': dates[day].isoformat() if day is not None else None,
            'under': round(deviation['under'] / SCALE, 4),
            'over': round(deviation['over'] / SCALE, 4),
        })

    return _result(solution['status'], request_id, seed, meals=meals, totals=totals, deviations=deviations,
                   warnings=warnings, objective=objective, solver=solver)


def apply_menu(request, data):
    """Persist the assignments chosen by the user, without recomputing anything."""
    space, user = request.space, request.user
    assignments = data['assignments']
    meal_type_ids = {a['meal_type_id'] for a in assignments}
    _require_ids(MealType.objects.filter(space=space, id__in=meal_type_ids), meal_type_ids, 'meal type')
    recipe_ids = {a['recipe_id'] for a in assignments}
    recipes = {r.id: r for r in visible_recipes(request).filter(id__in=recipe_ids)}
    _require_ids(Recipe.objects.filter(space=space, id__in=recipe_ids), recipe_ids, 'recipe')
    if len(recipes) != len(recipe_ids):
        raise PlanningError('recipe is not visible to this user')

    keys = {(a['date'], a['meal_type_id']) for a in assignments}
    if len(keys) != len(assignments):
        raise PlanningError('the same meal cell is assigned twice')
    first, last = min(k[0] for k in keys), max(k[0] for k in keys)
    existing = MealPlan.objects.filter(space=space, from_date__date__gte=first, from_date__date__lte=last)
    taken = {(timezone.localdate(p.from_date), p.meal_type_id) for p in existing}
    conflicts = sorted(f'{d.isoformat()}' for d, mt in keys if (d, mt) in taken)
    if conflicts:
        raise PlanningError(f'already planned: {", ".join(conflicts)}')

    meal_types = {m.id: m for m in MealType.objects.filter(space=space, id__in=meal_type_ids)}
    plans = []
    for a in assignments:
        meal_type = meal_types[a['meal_type_id']]
        moment = datetime.datetime.combine(a['date'], meal_type.time or datetime.time(0))
        moment = timezone.make_aware(moment)
        plans.append(MealPlan(recipe=recipes[a['recipe_id']], servings=a['servings'], created_by=user,
                              meal_type=meal_type, note='', from_date=moment, to_date=moment, space=space))
    MealPlan.objects.bulk_create(plans)

    for plan in plans:
        if data.get('addshopping', False):
            RecipeShoppingEditor(request).create(mealplan=plan, servings=plan.servings)
        else:
            post_save.send(sender=plan.__class__, instance=plan, created=True, update_fields=None)
    return len(plans)
