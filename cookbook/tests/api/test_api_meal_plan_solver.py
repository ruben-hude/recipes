import datetime
import itertools
from datetime import timedelta

import pytest
from django.contrib import auth
from django.urls import reverse
from django.utils import timezone
from django_scopes import scopes_disabled

from cookbook.helper.menu_planner.contract import (
    SCHEMA_VERSION,
    ContractError,
    evaluate,
    verify_solution,
)
from cookbook.models import (
    Food,
    Keyword,
    MealPlan,
    MealType,
    Property,
    PropertyType,
    Recipe,
    Step,
    Unit,
)

SOLVER_URL = 'api:meal-plan-solver-list'
APPLY_URL = 'api:meal-plan-solver-apply'
SOLVER_SERVICE = 'cookbook.helper.menu_planner.service.get_backend'


class BruteForceBackend:
    """Test double for the solver: enumerates free slots and keeps the best verified solution."""

    def solve(self, instance):
        free = [s for s in instance['slots'] if 'domain' in s]
        best = None
        for choice in itertools.product(*(s['domain'] for s in free)):
            picked = {s['id']: recipe for s, recipe in zip(free, choice)}
            assignments = [{'slot': s['id'], 'recipe': s['fixed'] if 'fixed' in s else picked[s['id']]}
                           for s in instance['slots']]
            evaluation = evaluate(instance, assignments)
            candidate = {
                'schema_version': SCHEMA_VERSION, 'request_id': instance['request_id'], 'status': 'OPTIMAL',
                'assignments': assignments, 'objective': evaluation['objective'],
                'deviations': evaluation['deviations'],
                'proven': {'nutrition': True},
                'stats': _stats(instance),
            }
            try:
                verify_solution(instance, candidate)
            except ContractError:
                continue
            key = evaluation['objective']['nutrition']
            if best is None or key < best[0]:
                best = (key, candidate)
        if best is None:
            return {'schema_version': SCHEMA_VERSION, 'request_id': instance['request_id'], 'status': 'INFEASIBLE',
                    'stats': _stats(instance)}
        return best[1]


def _stats(instance):
    return {'solver': 'brute-force', 'solver_version': '0', 'wall_time_ms': 0, 'solutions_found': 1,
            'threads': 1, 'seed': instance['limits']['seed']}


@pytest.fixture()
def use_backend(monkeypatch):
    monkeypatch.setattr(SOLVER_SERVICE, lambda: BruteForceBackend())


@pytest.fixture()
def solver_meal_type(space_1, u1_s1):
    return MealType.objects.get_or_create(name='solver', space=space_1,
                                          created_by=auth.get_user(u1_s1))[0]


@pytest.fixture()
def solver_keywords(space_1):
    with scopes_disabled():
        return Keyword.objects.create(name='solver_kw_a', space=space_1), Keyword.objects.create(
            name='solver_kw_b', space=space_1)


@pytest.fixture()
def solver_recipes(space_1, u1_s1, solver_keywords):
    kw_a, kw_b = solver_keywords
    user = auth.get_user(u1_s1)
    with scopes_disabled():
        r_a = Recipe.objects.create(name='Solver A', space=space_1, created_by=user, internal=True)
        r_a.keywords.add(kw_a)
        r_b = Recipe.objects.create(name='Solver B', space=space_1, created_by=user, internal=True)
        r_b.keywords.add(kw_b)
        r_ab = Recipe.objects.create(name='Solver AB', space=space_1, created_by=user, internal=True)
        r_ab.keywords.add(kw_a, kw_b)
    return r_a, r_b, r_ab


def _payload(meal_type, days=2, **overrides):
    start = timezone.localdate()
    payload = {
        'start_date': start.isoformat(),
        'end_date': (start + timedelta(days=days - 1)).isoformat(),
        'slots': [{'meal_type_id': meal_type.id, 'servings': 1}],
    }
    payload.update(overrides)
    return payload


def test_solver_permission(request, solver_meal_type, solver_recipes, use_backend):
    expected = {'a_u': 403, 'g1_s1': 200, 'u1_s1': 200, 'a1_s1': 200}
    for client_name, status_code in expected.items():
        client = request.getfixturevalue(client_name)
        r = client.post(reverse(SOLVER_URL), _payload(solver_meal_type), content_type='application/json')
        assert r.status_code == status_code, client_name


def test_solver_without_backend_is_unavailable(u1_s1, solver_meal_type, solver_recipes):
    r = u1_s1.post(reverse(SOLVER_URL), _payload(solver_meal_type), content_type='application/json')
    assert r.status_code == 503


def test_solver_proposes_meals_without_writing(u1_s1, solver_meal_type, solver_recipes, solver_keywords, use_backend):
    kw_a, _ = solver_keywords
    payload = _payload(solver_meal_type, constraints=[{'type': 'keyword_include', 'keywords': [kw_a.id],
                                                       'mode': 'and'}])
    r = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json')
    assert r.status_code == 200
    body = r.json()
    assert body['status'] == 'OPTIMAL'
    assert len(body['meals']) == 2
    assert {m['recipe_id'] for m in body['meals']} <= {solver_recipes[0].id, solver_recipes[2].id}
    assert all(m['source'] == 'generated' for m in body['meals'])
    with scopes_disabled():
        assert MealPlan.objects.count() == 0


def test_seed_is_drawn_per_request_and_returned(u1_s1, solver_meal_type, solver_recipes, use_backend):
    def solve(**options):
        r = u1_s1.post(reverse(SOLVER_URL), _payload(solver_meal_type, options=options),
                       content_type='application/json')
        assert r.status_code == 200
        body = r.json()
        assert body['solver']['seed'] == body['seed']
        return body['seed']

    assert solve(seed=0) == 0
    assert solve(seed=12) == 12
    assert len({solve() for _ in range(3)}) > 1


def test_empty_domain_reports_the_blocking_filter(u1_s1, solver_meal_type, solver_recipes, space_1, use_backend):
    with scopes_disabled():
        kw_c = Keyword.objects.create(name='solver_kw_unused', space=space_1)
    payload = _payload(solver_meal_type, constraints=[{'type': 'keyword_include', 'keywords': [kw_c.id],
                                                       'mode': 'or'}])
    r = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json')
    body = r.json()
    assert body['status'] == 'INFEASIBLE'
    assert body['meals'] == []
    assert body['diagnostics'][0]['kind'] == 'empty_domain'
    assert 'keyword_include' in body['diagnostics'][0]['blocked_by']


def test_keyword_exclude_removes_recipes(u1_s1, solver_meal_type, solver_recipes, solver_keywords, use_backend):
    kw_a, _ = solver_keywords
    payload = _payload(solver_meal_type, days=1, constraints=[{'type': 'keyword_exclude', 'keywords': [kw_a.id],
                                                               'mode': 'or'}])
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    assert body['status'] == 'OPTIMAL'
    assert [m['recipe_id'] for m in body['meals']] == [solver_recipes[1].id]


def test_max_repeat_makes_too_few_recipes_infeasible(u1_s1, solver_meal_type, solver_recipes, solver_keywords,
                                                     use_backend):
    kw_a, _ = solver_keywords
    payload = _payload(solver_meal_type, days=3, constraints=[{'type': 'keyword_include', 'keywords': [kw_a.id],
                                                               'mode': 'or'}])
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    assert body['status'] == 'INFEASIBLE'


def test_existing_meal_is_fixed_and_its_cell_not_refilled(u1_s1, space_1, solver_meal_type, solver_recipes,
                                                          use_backend):
    user = auth.get_user(u1_s1)
    with scopes_disabled():
        MealPlan.objects.create(recipe=solver_recipes[1], space=space_1, meal_type=solver_meal_type,
                                from_date=timezone.now(), to_date=timezone.now(), created_by=user)
    body = u1_s1.post(reverse(SOLVER_URL), _payload(solver_meal_type), content_type='application/json').json()
    assert body['status'] == 'OPTIMAL'
    sources = sorted(m['source'] for m in body['meals'])
    assert sources == ['existing', 'generated']
    assert len(body['meals']) == 2


def test_existing_meal_can_be_left_out_of_the_count(u1_s1, space_1, solver_meal_type, solver_recipes, use_backend):
    user = auth.get_user(u1_s1)
    with scopes_disabled():
        MealPlan.objects.create(recipe=solver_recipes[1], space=space_1, meal_type=solver_meal_type,
                                from_date=timezone.now(), to_date=timezone.now(), created_by=user)
    payload = _payload(solver_meal_type, options={'account_existing_meals': False})
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    assert [m['source'] for m in body['meals']] == ['generated']


def test_locked_meal_is_kept(u1_s1, solver_meal_type, solver_recipes, use_backend):
    locked_day = timezone.localdate() + timedelta(days=1)
    payload = _payload(solver_meal_type, locked=[{'date': locked_day.isoformat(),
                                                  'meal_type_id': solver_meal_type.id,
                                                  'recipe_id': solver_recipes[0].id}])
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    locked = [m for m in body['meals'] if m['source'] == 'locked']
    assert len(locked) == 1
    assert locked[0]['recipe_id'] == solver_recipes[0].id
    assert locked[0]['date'] == locked_day.isoformat()


@pytest.mark.parametrize('overrides', [
    {'end_date': (timezone.localdate() - timedelta(days=1)).isoformat()},
    {'end_date': (timezone.localdate() + timedelta(days=14)).isoformat()},
    {'slots': [{'meal_type_id': 999999, 'servings': 1}]},
    {'slots': [{'meal_type_id': 1, 'servings': 1}, {'meal_type_id': 1, 'servings': 2}]},
    {'constraints': [{'type': 'max_repeat', 'max': 0}]},
    {'constraints': [{'type': 'nutrition', 'property_type_id': 1, 'min': 5, 'max': 1}]},
    {'constraints': [{'type': 'unknown'}]},
])
def test_invalid_requests_are_rejected(u1_s1, solver_meal_type, solver_recipes, use_backend, overrides):
    payload = _payload(solver_meal_type, **overrides)
    r = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json')
    assert r.status_code == 400


def test_apply_creates_the_chosen_meals(u1_s1, space_1, solver_meal_type, solver_recipes):
    day = timezone.localdate() + timedelta(days=5)
    payload = {'assignments': [{'date': day.isoformat(), 'meal_type_id': solver_meal_type.id,
                                'recipe_id': solver_recipes[0].id, 'servings': 2}]}
    r = u1_s1.post(reverse(APPLY_URL), payload, content_type='application/json')
    assert r.status_code == 200
    assert r.json() == {'created': 1}
    with scopes_disabled():
        plan = MealPlan.objects.get(space=space_1, recipe=solver_recipes[0])
        assert timezone.localdate(plan.from_date) == day
        assert plan.servings == 2


def test_apply_refuses_an_occupied_cell(u1_s1, space_1, solver_meal_type, solver_recipes):
    day = timezone.localdate() + timedelta(days=6)
    moment = timezone.make_aware(datetime.datetime.combine(day, datetime.time(12)))
    with scopes_disabled():
        MealPlan.objects.create(recipe=solver_recipes[1], space=space_1, meal_type=solver_meal_type,
                                from_date=moment, to_date=moment, created_by=auth.get_user(u1_s1))
    payload = {'assignments': [{'date': day.isoformat(), 'meal_type_id': solver_meal_type.id,
                                'recipe_id': solver_recipes[0].id, 'servings': 1}]}
    r = u1_s1.post(reverse(APPLY_URL), payload, content_type='application/json')
    assert r.status_code == 400
    with scopes_disabled():
        assert MealPlan.objects.filter(space=space_1, recipe=solver_recipes[0]).count() == 0


@pytest.fixture()
def solver_nutrition(space_1, u1_s1, solver_recipes):
    with scopes_disabled():
        unit_gram = Unit.objects.create(name='solver gram', base_unit='g', space=space_1)
        food_light = Food.objects.create(name='solver light', space=space_1, properties_food_unit=unit_gram,
                                         properties_food_amount=100)
        food_heavy = Food.objects.create(name='solver heavy', space=space_1, properties_food_unit=unit_gram,
                                         properties_food_amount=100)
        kcal = PropertyType.objects.create(name='solver kcal', unit='kcal', category=PropertyType.NUTRITION,
                                           space=space_1)
        light = Property.objects.create(property_amount=100, property_type=kcal, space=space_1)
        heavy = Property.objects.create(property_amount=400, property_type=kcal, space=space_1)
        food_light.properties.add(light)
        food_heavy.properties.add(heavy)
        for recipe, food in ((solver_recipes[0], food_light), (solver_recipes[1], food_heavy),
                             (solver_recipes[2], food_light)):
            step = Step.objects.create(instruction='solver step', space=space_1)
            step.ingredients.create(amount=100, unit=unit_gram, food=food, space=space_1)
            recipe.steps.add(step)
    return kcal


def test_nutrition_range_selects_recipes_by_calories(u1_s1, solver_meal_type, solver_recipes, solver_nutrition,
                                                     use_backend):
    payload = _payload(solver_meal_type, days=1, constraints=[
        {'type': 'nutrition', 'property_type_id': solver_nutrition.id, 'period': 'day', 'min': 350, 'max': 450}])
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    assert body['status'] == 'OPTIMAL'
    assert [m['recipe_id'] for m in body['meals']] == [solver_recipes[1].id]
    assert body['totals']['days'][0]['values'][str(solver_nutrition.id)] == 400
    assert body['deviations'][0]['under'] == 0 and body['deviations'][0]['over'] == 0


def test_recipe_without_nutrition_is_excluded_with_warning(u1_s1, space_1, solver_meal_type, solver_recipes,
                                                           solver_nutrition, use_backend):
    with scopes_disabled():
        Recipe.objects.filter(id=solver_recipes[1].id).update(servings=0)
    payload = _payload(solver_meal_type, days=1, constraints=[
        {'type': 'nutrition', 'property_type_id': solver_nutrition.id, 'period': 'day', 'min': 50, 'max': 150}])
    body = u1_s1.post(reverse(SOLVER_URL), payload, content_type='application/json').json()
    assert all(m['recipe_id'] != solver_recipes[1].id for m in body['meals'])
    assert any('excluded' in w for w in body['warnings'])
