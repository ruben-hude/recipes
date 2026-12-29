import itertools

from cookbook.helper.menu_planner.contract import (
    SCHEMA_VERSION,
    ContractError,
    evaluate,
    verify_solution,
)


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
