import os
import random
import stat
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib import auth
from django.urls import reverse
from django.utils import timezone
from django_scopes import scopes_disabled

from cookbook.helper.menu_planner.backends.base import SolverUnavailable, get_backend
from cookbook.helper.menu_planner.backends.choco import ChocoBackend
from cookbook.helper.menu_planner.contract import (
    SCHEMA_VERSION,
    ContractError,
    validate_instance,
    verify_solution,
)
from cookbook.models import MealType, Recipe
from cookbook.tests.menu_planner_brute_force import BruteForceBackend

BACKEND_PATH = 'cookbook.helper.menu_planner.backends.choco.ChocoBackend'

# the CI builds the solver first: there, a missing jar must fail instead of skipping the comparison
needs_solver = pytest.mark.skipif(
    not Path(django_settings.MEAL_PLANNER_SOLVER_JAR).is_file() and not os.getenv('CI'),
    reason='solver not built, run "./mvnw package" in solver/')


def _random_range(rng, range_id, nutrient, day):
    center = rng.randint(0, 60) if day is not None else rng.randint(30, 200)
    lo, hi = center, center + rng.randint(0, 15)
    bound = rng.choice(['both', 'lo', 'hi'])
    return {
        'id': range_id,
        'nutrient': nutrient,
        'scope': {'kind': 'day', 'day': day} if day is not None else {'kind': 'plan'},
        'lo': None if bound == 'hi' else lo,
        'hi': None if bound == 'lo' else hi,
        'weight': None if rng.random() < 0.15 else rng.randint(1, 20),
    }


def _random_instance(seed, stop_at):
    """Small instance covering every constraint kind, with fixed slots, several tables and day offsets."""
    rng = random.Random(seed)
    horizon = rng.randint(1, 4)
    universe = rng.randint(2, 6)
    nutrients = rng.randint(1, 2)
    slots = []
    for n in range(rng.randint(1, 5)):
        slot = {'id': f's{n}', 'day': rng.randrange(horizon), 'table': rng.choice(['t0', 't1'])}
        if rng.random() < 0.25:
            slot['fixed'] = rng.randrange(universe)
        else:
            slot['domain'] = sorted(rng.sample(range(universe), rng.randint(1, universe)))
        slots.append(slot)
    ranges = [_random_range(rng, f'r{p}:d{d}', p, d) for p in range(nutrients) for d in range(horizon)
              if rng.random() < 0.6]
    ranges += [_random_range(rng, f'r{p}:plan', p, None) for p in range(nutrients) if rng.random() < 0.6]
    constraints = [{'kind': 'max_repeat', 'max': rng.randint(1, 3)}]
    if rng.random() < 0.5:
        constraints.append({'kind': 'min_gap', 'days': rng.randint(2, 5)})
    if rng.random() < 0.5:
        low, high = sorted((rng.randint(0, 2), rng.randint(0, 3)))
        constraints.append({
            'kind': 'count', 'id': 'k0',
            'slots': [s['id'] for s in rng.sample(slots, rng.randint(1, len(slots)))],
            'recipes': sorted(rng.sample(range(universe), rng.randint(1, universe))),
            'min': low, 'max': rng.choice([None, high]),
        })
    return validate_instance({
        'schema_version': SCHEMA_VERSION,
        'request_id': f'random-{seed}',
        'limits': {'time_limit_ms': 10000, 'threads': 1, 'seed': seed, 'max_int': 2147483647},
        'horizon_days': horizon,
        'nutrients': [{} for _ in range(nutrients)],
        'tables': [{'id': t, 'values': [[rng.randint(0, 50) for _ in range(universe)] for _ in range(nutrients)]}
                   for t in ('t0', 't1')],
        'slots': slots,
        'day_offsets': [[rng.choice([0, 0, 7]) for _ in range(nutrients)] for _ in range(horizon)],
        'ranges': ranges,
        'constraints': constraints,
        'objective': {'stop_at': stop_at},
    })


@needs_solver
@pytest.mark.parametrize('seed', range(60))
def test_optimum_matches_brute_force(seed):
    instance = _random_instance(seed, stop_at=0)
    expected = BruteForceBackend().solve(instance)
    solution = ChocoBackend().solve(instance)
    verify_solution(instance, solution)
    assert solution['status'] == expected['status']
    assert solution.get('objective') == expected.get('objective')


@needs_solver
@pytest.mark.parametrize('seed', range(20))
def test_threshold_gives_a_good_enough_menu(seed):
    instance = _random_instance(seed, stop_at=100)
    expected = BruteForceBackend().solve(instance)
    solution = ChocoBackend().solve(instance)
    verify_solution(instance, solution)
    if expected['status'] == 'INFEASIBLE':
        assert solution['status'] == 'INFEASIBLE'
        return
    value, optimum = solution['objective']['nutrition'], expected['objective']['nutrition']
    assert value >= optimum
    if solution['status'] == 'OPTIMAL':
        assert value == optimum
    else:
        assert solution['status'] == 'FEASIBLE'
        assert value <= 100


def test_random_instances_cover_both_outcomes():
    statuses = [BruteForceBackend().solve(_random_instance(seed, 0))['status'] for seed in range(60)]
    assert min(statuses.count('OPTIMAL'), statuses.count('INFEASIBLE')) >= 10


@needs_solver
def test_solver_error_is_reported():
    instance = _random_instance(0, 0)
    instance['limits']['max_int'] = 1
    instance['tables'] = [{'id': t['id'], 'values': [[r % 2 for r in range(len(row))] for row in t['values']]}
                          for t in instance['tables']]
    instance['day_offsets'] = [[1] * len(row) for row in instance['day_offsets']]
    instance['slots'] = [{'id': f's{n}', 'day': 0, 'table': 't0', 'domain': [0, 1]} for n in range(3)]
    instance['ranges'] = [{'id': 'r', 'nutrient': 0, 'scope': {'kind': 'plan'}, 'lo': 1, 'hi': 1, 'weight': 1}]
    instance['constraints'] = []
    solution = ChocoBackend().solve(instance)
    assert verify_solution(instance, solution) is None
    assert solution['error']['code'] == 'INT_OVERFLOW'


@pytest.fixture()
def fake_java(settings, tmp_path):
    """Replaces java by a shell script, so that failures of the process can be simulated."""
    jar = tmp_path / 'menu-solver.jar'
    jar.touch()
    java = tmp_path / 'java'
    settings.MEAL_PLANNER_SOLVER_JAR = str(jar)
    settings.MEAL_PLANNER_SOLVER_JAVA = str(java)

    def install(script):
        java.write_text(f'#!/bin/sh\n{script}\n')
        java.chmod(java.stat().st_mode | stat.S_IXUSR)

    return install


@pytest.mark.parametrize('script', ['echo boom >&2; exit 1', 'cat > /dev/null; echo "not json"', 'cat > /dev/null'])
def test_process_failures_make_the_solver_unavailable(fake_java, script):
    fake_java(script)
    with pytest.raises(SolverUnavailable):
        ChocoBackend().solve(_random_instance(0, 0))


def test_process_is_killed_after_the_time_limit(fake_java, monkeypatch):
    fake_java('exec sleep 30')
    monkeypatch.setattr('cookbook.helper.menu_planner.backends.choco.TIMEOUT_MARGIN_S', 0)
    instance = _random_instance(0, 0)
    instance['limits']['time_limit_ms'] = 200
    with pytest.raises(SolverUnavailable, match='in time'):
        ChocoBackend().solve(instance)


def test_process_does_not_receive_the_environment(fake_java, monkeypatch, tmp_path):
    monkeypatch.setenv('SECRET_KEY', 'do-not-leak')
    fake_java(f'cat > /dev/null; env > {tmp_path}/env; echo "{{}}"')
    ChocoBackend().solve(_random_instance(0, 0))
    assert 'do-not-leak' not in (tmp_path / 'env').read_text()


def test_missing_java_or_jar_makes_the_solver_unavailable(fake_java, settings, tmp_path):
    with pytest.raises(SolverUnavailable, match='could not be started'):
        ChocoBackend().solve(_random_instance(0, 0))
    settings.MEAL_PLANNER_SOLVER_JAR = str(tmp_path / 'missing.jar')
    with pytest.raises(SolverUnavailable, match='not installed'):
        ChocoBackend().solve(_random_instance(0, 0))


def test_invalid_instance_is_refused_before_starting_java():
    with pytest.raises(ContractError):
        ChocoBackend().solve({})


def test_backend_is_selected_by_the_setting(settings):
    assert get_backend() is None
    settings.MEAL_PLANNER_SOLVER_BACKEND = BACKEND_PATH
    assert isinstance(get_backend(), ChocoBackend)


@needs_solver
def test_api_proposes_a_menu_with_choco(settings, u1_s1, space_1):
    settings.MEAL_PLANNER_SOLVER_BACKEND = BACKEND_PATH
    user = auth.get_user(u1_s1)
    with scopes_disabled():
        meal_type = MealType.objects.get_or_create(name='choco', space=space_1, created_by=user)[0]
        for name in ('Choco A', 'Choco B', 'Choco C'):
            Recipe.objects.create(name=name, space=space_1, created_by=user, internal=True)
    today = timezone.localdate()
    r = u1_s1.post(reverse('api:meal-plan-solver-list'), {
        'start_date': today.isoformat(), 'end_date': (today + timezone.timedelta(days=1)).isoformat(),
        'slots': [{'meal_type_id': meal_type.id, 'servings': 1}], 'options': {'seed': 4},
    }, content_type='application/json')
    assert r.status_code == 200
    body = r.json()
    assert body['status'] == 'OPTIMAL'
    assert body['solver']['solver'] == 'choco'
    assert body['solver']['seed'] == body['seed'] == 4
    assert len({m['recipe_id'] for m in body['meals']}) == 2
