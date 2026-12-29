"""Compare every model with the brute force on tiny random instances: optimum, infeasibility and explanation."""
import sys
from concurrent.futures import ThreadPoolExecutor

from instance import brute_force, random_instance
from run import run

EXACT = ['highs', 'highs-strong', 'cpsat', 'choco-random', 'choco-guided', 'mzn-highs', 'mzn-choco', 'mzn-cpsat', 'mzn-chuffed']


def check(config, seed, explain):
    inst = random_instance(seed)
    expected = brute_force(inst, explain)
    result = run(config, inst, limit=20, explain=explain)
    ok = result['value'] == expected and not result['invalid'] \
        and result['status'] == ('INFEASIBLE' if expected is None else 'OPTIMAL')
    return ok, config, seed, explain, expected, {k: result.get(k) for k in ('status', 'value', 'claimed', 'invalid', 'error')}


def main(configs, count):
    jobs = [(c, s, e) for c in configs for s in range(count) for e in (False, True)]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda job: check(*job), jobs))
    for config in configs:
        mine = [r for r in results if r[1] == config]
        print(f'{config}: {sum(r[0] for r in mine)}/{len(mine)}')
        for r in [r for r in mine if not r[0]][:3]:
            print('   ', r[2:])
    return all(r[0] for r in results)


if __name__ == '__main__':
    names = sys.argv[2].split(',') if len(sys.argv) > 2 else EXACT
    sys.exit(not main(names, int(sys.argv[1]) if len(sys.argv) > 1 else 40))
