import copy

import pytest

from cookbook.helper.menu_planner.contract import (
    ContractError,
    evaluate,
    validate_instance,
    validate_solution,
    verify_solution,
)

INSTANCE = {
    'schema_version': '2.0',
    'request_id': 'example-a',
    'limits': {'time_limit_ms': 5000, 'threads': 1, 'seed': 42, 'max_int': 2147483647},
    'horizon_days': 3,
    'nutrients': [{'label': 'kcal'}],
    'tables': [{'id': 't0', 'values': [[500, 700, 900, 600]]}],
    'slots': [
        {'id': 's0', 'day': 0, 'table': 't0', 'domain': [0, 1, 2, 3]},
        {'id': 's1', 'day': 1, 'table': 't0', 'domain': [0, 1, 2, 3]},
        {'id': 's2', 'day': 2, 'table': 't0', 'domain': [0, 1, 2, 3]},
    ],
    'day_offsets': [[0], [0], [0]],
    'ranges': [
        {'id': 'c0', 'nutrient': 0, 'scope': {'kind': 'day', 'day': 0}, 'lo': 550, 'hi': 800, 'weight': 1},
        {'id': 'c1', 'nutrient': 0, 'scope': {'kind': 'day', 'day': 1}, 'lo': 550, 'hi': 800, 'weight': 1},
        {'id': 'c2', 'nutrient': 0, 'scope': {'kind': 'day', 'day': 2}, 'lo': 550, 'hi': 800, 'weight': 1},
        {'id': 'c3', 'nutrient': 0, 'scope': {'kind': 'plan'}, 'lo': 1800, 'hi': 2100, 'weight': 1},
    ],
    'constraints': [{'kind': 'max_repeat', 'max': 1}],
    'objective': {'stop_at': 0},
}

STATS = {'solver': 'example', 'solver_version': '0', 'wall_time_ms': 3,
         'solutions_found': 2, 'threads': 1, 'seed': 42}

SOLUTION = {
    'schema_version': '2.0',
    'request_id': 'example-a',
    'status': 'OPTIMAL',
    'assignments': [{'slot': 's0', 'recipe': 0}, {'slot': 's1', 'recipe': 1}, {'slot': 's2', 'recipe': 3}],
    'objective': {'nutrition': 50},
    'deviations': [
        {'range': 'c0', 'under': 50, 'over': 0},
        {'range': 'c1', 'under': 0, 'over': 0},
        {'range': 'c2', 'under': 0, 'over': 0},
        {'range': 'c3', 'under': 0, 'over': 0},
    ],
    'proven': {'nutrition': True},
    'stats': STATS,
}


def _instance(**changes):
    data = copy.deepcopy(INSTANCE)
    data.update(changes)
    return data


def _solution(**changes):
    data = copy.deepcopy(SOLUTION)
    data.update(changes)
    return data


def _error_code(callable_, *args):
    with pytest.raises(ContractError) as info:
        callable_(*args)
    return info.value.code


def test_example_instance_is_valid():
    assert validate_instance(copy.deepcopy(INSTANCE)) == INSTANCE


def test_example_solution_is_verified():
    evaluation = verify_solution(INSTANCE, copy.deepcopy(SOLUTION))
    assert evaluation['objective'] == {'nutrition': 50}
    assert evaluation['plan'] == [1800]


def test_evaluate_without_max_repeat_reaches_zero():
    instance = _instance(constraints=[])
    assignments = [{'slot': 's0', 'recipe': 1}, {'slot': 's1', 'recipe': 3}, {'slot': 's2', 'recipe': 1}]
    assert evaluate(instance, assignments)['objective']['nutrition'] == 0


def test_unknown_instance_field_is_rejected():
    assert _error_code(validate_instance, _instance(extra=1)) == 'INVALID_INPUT'


def test_unsupported_version_is_reported():
    assert _error_code(validate_instance, _instance(schema_version='1.0')) == 'UNSUPPORTED_VERSION'


def test_domain_index_out_of_bounds_is_rejected():
    instance = _instance()
    instance['slots'][0]['domain'] = [0, 4]
    assert _error_code(validate_instance, instance) == 'INVALID_INPUT'


def test_unsorted_domain_is_rejected():
    instance = _instance()
    instance['slots'][0]['domain'] = [1, 0]
    assert _error_code(validate_instance, instance) == 'INVALID_INPUT'


def test_negative_stop_threshold_is_rejected():
    assert _error_code(validate_instance, _instance(objective={'stop_at': -1})) == 'INVALID_INPUT'


def test_range_needs_one_bound():
    instance = _instance()
    instance['ranges'][0]['lo'] = None
    instance['ranges'][0]['hi'] = None
    assert _error_code(validate_instance, instance) == 'INVALID_INPUT'


def test_fixed_slot_keeps_its_recipe():
    instance = _instance()
    instance['slots'][0] = {'id': 's0', 'day': 0, 'table': 't0', 'fixed': 2}
    solution = _solution()
    assert _error_code(verify_solution, instance, solution) == 'INTERNAL'


def test_missing_slot_assignment_is_rejected():
    solution = _solution(assignments=SOLUTION['assignments'][:2])
    assert _error_code(validate_solution, solution, INSTANCE) == 'INTERNAL'


def test_recipe_outside_domain_is_rejected():
    instance = _instance()
    instance['slots'][2]['domain'] = [0, 1, 2]
    assert _error_code(verify_solution, instance, _solution()) == 'INTERNAL'


def test_repeated_recipe_breaks_max_repeat():
    solution = _solution(assignments=[{'slot': 's0', 'recipe': 1}, {'slot': 's1', 'recipe': 3},
                                      {'slot': 's2', 'recipe': 1}])
    assert _error_code(verify_solution, INSTANCE, solution) == 'INTERNAL'


def test_min_gap_breaks_on_adjacent_repeat():
    instance = _instance(constraints=[{'kind': 'min_gap', 'days': 2}])
    solution = _solution(assignments=[{'slot': 's0', 'recipe': 1}, {'slot': 's1', 'recipe': 1},
                                      {'slot': 's2', 'recipe': 3}])
    assert _error_code(verify_solution, instance, solution) == 'INTERNAL'


def test_mismatched_objective_is_rejected():
    solution = _solution(objective={'nutrition': 0})
    assert _error_code(verify_solution, INSTANCE, solution) == 'INTERNAL'


def test_infeasible_solution_carries_no_assignments():
    solution = {'schema_version': '2.0', 'request_id': 'example-a', 'status': 'INFEASIBLE', 'stats': STATS}
    assert verify_solution(INSTANCE, solution) is None


def test_infeasible_solution_with_assignments_is_rejected():
    solution = {'schema_version': '2.0', 'request_id': 'example-a', 'status': 'INFEASIBLE',
                'assignments': SOLUTION['assignments'], 'stats': STATS}
    assert _error_code(validate_solution, solution, INSTANCE) == 'INTERNAL'


def test_error_status_requires_error_object():
    solution = {'schema_version': '2.0', 'request_id': 'example-a', 'status': 'ERROR', 'stats': STATS}
    assert _error_code(validate_solution, solution, INSTANCE) == 'INTERNAL'


def test_request_id_mismatch_is_rejected():
    solution = _solution(request_id='other')
    assert _error_code(validate_solution, solution, INSTANCE) == 'INTERNAL'
