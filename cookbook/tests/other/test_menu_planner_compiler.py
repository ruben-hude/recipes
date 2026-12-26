from decimal import Decimal

from cookbook.helper.menu_planner.compiler import (
    GAMMA_MAX,
    SCALE,
    STOP_TOLERANCE,
    compile_problem,
)
from cookbook.helper.menu_planner.contract import validate_instance
from cookbook.helper.menu_planner.model import (
    CountTarget,
    NutritionTarget,
    Problem,
    Slot,
)


def _problem(**changes):
    values = {
        'request_id': 'compile-test',
        'horizon_days': 2,
        'property_type_ids': [5],
        'recipe_values': {10: {5: 150.0}, 20: {5: 400.0}, 30: None},
        'slots': [
            Slot(key='a', day=0, meal_type_id=1, servings=Decimal(2), allowed=frozenset({10, 20})),
            Slot(key='b', day=1, meal_type_id=1, servings=Decimal(2), allowed=frozenset({10, 20})),
        ],
        'targets': [],
        'counts': [],
        'seed': 7,
    }
    values.update(changes)
    return Problem(**values)


def test_compiled_instance_is_valid_contract_input():
    compiled = compile_problem(_problem())
    assert compiled.instance is not None
    validate_instance(compiled.instance)
    assert compiled.recipe_ids == [10, 20]


def test_table_values_are_scaled_by_servings():
    compiled = compile_problem(_problem())
    table = compiled.instance['tables'][0]
    assert table['values'] == [[round(SCALE * 2 * 150), round(SCALE * 2 * 400)]]


def test_unknown_nutrition_is_excluded_from_domains():
    problem = _problem(slots=[Slot(key='a', day=0, meal_type_id=1, servings=Decimal(1),
                                   allowed=frozenset({30}))])
    compiled = compile_problem(problem)
    assert compiled.instance is None
    assert compiled.diagnostics == [{'kind': 'empty_domain', 'slot': 'a'}]


def test_fixed_slot_keeps_its_recipe_index():
    problem = _problem(slots=[
        Slot(key='fixed', day=0, meal_type_id=2, servings=Decimal(1), recipe_id=20),
        Slot(key='free', day=1, meal_type_id=1, servings=Decimal(1), allowed=frozenset({10})),
    ])
    compiled = compile_problem(problem)
    fixed = compiled.instance['slots'][0]
    assert fixed['fixed'] == compiled.recipe_ids.index(20)
    assert compiled.slot_keys['s0'] == 'fixed'


def test_seed_only_reaches_the_solver_limits():
    first = compile_problem(_problem(seed=3)).instance
    other = compile_problem(_problem(seed=4)).instance
    assert (first.pop('limits')['seed'], other.pop('limits')['seed']) == (3, 4)
    assert first == other


def test_stop_threshold_grows_with_the_number_of_soft_ranges():
    def target(hard):
        return NutritionTarget(id='n0', property_type_id=5, period='day', lo=Decimal(1000), hi=None,
                               weight=1, hard=hard)

    soft = compile_problem(_problem(targets=[target(False)])).instance
    assert soft['objective'] == {'stop_at': round(STOP_TOLERANCE * GAMMA_MAX * 2)}
    assert compile_problem(_problem(targets=[target(True)])).instance['objective'] == {'stop_at': 0}


def test_stop_threshold_follows_the_reduced_scale():
    target = NutritionTarget(id='n0', property_type_id=5, period='plan', lo=Decimal(1800), hi=Decimal(2100),
                             weight=1, hard=False)
    compiled = compile_problem(_problem(targets=[target], max_int=50000))
    assert compiled.instance['objective']['stop_at'] < STOP_TOLERANCE * GAMMA_MAX


def test_period_day_creates_one_range_per_day():
    target = NutritionTarget(id='n0', property_type_id=5, period='day', lo=Decimal(1000), hi=None,
                             weight=2, hard=False)
    compiled = compile_problem(_problem(targets=[target]))
    ranges = compiled.instance['ranges']
    assert [r['scope'] for r in ranges] == [{'kind': 'day', 'day': 0}, {'kind': 'day', 'day': 1}]
    assert all(r['lo'] == 1000 * SCALE and r['hi'] is None and r['weight'] >= 1 for r in ranges)


def test_hard_range_has_no_weight():
    target = NutritionTarget(id='n0', property_type_id=5, period='plan', lo=Decimal(1), hi=Decimal(2),
                             weight=1, hard=True)
    compiled = compile_problem(_problem(targets=[target]))
    assert compiled.instance['ranges'][0]['weight'] is None
    assert compiled.range_meta['n0:plan']['hard'] is True


def test_soft_weight_is_scaled_into_the_integer_budget():
    target = NutritionTarget(id='n0', property_type_id=5, period='plan', lo=Decimal(1800), hi=Decimal(2100),
                             weight=1, hard=False)
    compiled = compile_problem(_problem(targets=[target], max_int=10**6))
    weight = compiled.instance['ranges'][0]['weight']
    assert 1 <= weight <= 10**6


def test_bounds_too_large_for_max_int_are_reported():
    target = NutritionTarget(id='n0', property_type_id=5, period='plan', lo=Decimal(1800), hi=Decimal(2100),
                             weight=1, hard=False)
    compiled = compile_problem(_problem(targets=[target], max_int=100))
    assert compiled.instance is None
    assert compiled.diagnostics == [{'kind': 'int_overflow'}]


def test_count_without_matching_recipe_and_minimum_is_infeasible():
    count = CountTarget(id='k0', slot_keys=['a', 'b'], recipe_ids=frozenset({99}), lo=1, hi=None)
    compiled = compile_problem(_problem(counts=[count]))
    assert compiled.instance is None
    assert compiled.diagnostics == [{'kind': 'count', 'constraint': 'k0'}]


def test_count_without_matching_recipe_and_no_minimum_is_skipped():
    count = CountTarget(id='k0', slot_keys=['a', 'b'], recipe_ids=frozenset({99}), lo=None, hi=1)
    compiled = compile_problem(_problem(counts=[count]))
    assert compiled.instance is not None
    assert all(c['kind'] != 'count' for c in compiled.instance['constraints'])


def test_without_nutrition_a_placeholder_nutrient_keeps_the_universe():
    compiled = compile_problem(_problem(property_type_ids=[], recipe_values={10: {}, 20: {}}))
    validate_instance(compiled.instance)
    assert compiled.instance['nutrients'] == [{'label': 'none'}]
