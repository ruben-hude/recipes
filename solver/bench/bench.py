"""Run the benchmark suites: python bench.py [suite ...] [--jobs n]. One JSON line per run in results/<suite>.jsonl."""
import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from instance import FAMILIES, generate, load_pool, without
from run import run

RESULTS = Path(__file__).parent / 'results'
REAL = {
    '7j-1r-100': dict(days=7, meals=1, recipes=100), '7j-1r-500': dict(days=7, meals=1, recipes=500),
    '7j-3r-200': dict(days=7, meals=3, recipes=200), '7j-3r-500': dict(days=7, meals=3, recipes=500),
    '7j-3r-2000': dict(days=7, meals=3, recipes=2000), '14j-1r-500': dict(days=14, meals=1, recipes=500),
    '14j-3r-500': dict(days=14, meals=3, recipes=500), '14j-3r-2000': dict(days=14, meals=3, recipes=2000),
    '7j-3r-500-serré': dict(days=7, meals=3, recipes=500, tight=True),
    '14j-3r-2000-serré': dict(days=14, meals=3, recipes=2000, tight=True),
    '7j-3r-500-infaisable': dict(days=7, meals=3, recipes=500, infeasible=True),
    '14j-3r-2000-infaisable': dict(days=14, meals=3, recipes=2000, infeasible=True),
}
FIVE = (10, 12, 15, 17, 20)
SCALE = {
    '1: 7×1×100×3': dict(days=7, meals=1, recipes=100), '2: 7×3×500×3': dict(days=7, meals=3, recipes=500),
    '3: 14×3×1000×3': dict(days=14, meals=3, recipes=1000), '4: 14×3×2000×3': dict(days=14, meals=3, recipes=2000),
    '5: 14×3×5000×3': dict(days=14, meals=3, recipes=5000),
    '6: 14×5×10000×5': dict(days=14, meals=5, recipes=10000, portions=FIVE),
    '7: 28×5×20000×5': dict(days=28, meals=5, recipes=20000, portions=FIVE),
    '8: 56×5×30000×5': dict(days=56, meals=5, recipes=30000, portions=FIVE),
}


def v1_only(inst):
    for family in ('portions', 'budget', 'taste', 'shopping', 'expiry'):
        inst = without(inst, family)
    return inst


def jobs_of(suite, pool):
    """(config, instance, limit, seed, explain) for every run of a suite."""
    if suite in ('real', 'minizinc', 'explain', 'stop', 'stop-v1'):
        instances = {n: generate(pool, n, 1000 + i, **a) for i, (n, a) in enumerate(REAL.items())}
    if suite == 'real':
        seeds = {'highs': 2, 'highs-s60': 5, 'highs-lns': 5, 'choco-random': 5, 'choco-guided': 2, 'choco-lns': 5, 'choco-lns-s60': 5}
        return [(c, i, 10, s, False) for c, n in seeds.items() for i in instances.values() for s in range(n)]
    if suite == 'minizinc':
        return [(c, i, 10, 0, False) for c in ('mzn-highs', 'mzn-choco', 'mzn-cpsat', 'mzn-chuffed', 'cpsat')
                for i in instances.values()]
    if suite == 'stop-v1':  # what the application supports today
        return [(c, v1_only(i), 10, s, False, 0.01) for c in ('choco-random', 'choco-lns-blind', 'choco-lns', 'highs', 'highs-lns')
                for n, i in instances.items() if 'infaisable' not in n for s in range(3)]
    if suite == 'stop':
        return [(c, i, 10, s, False, 0.01) for c in ('choco-random', 'choco-guided', 'choco-lns-blind', 'choco-lns', 'highs-s60', 'highs-lns')
                for n, i in instances.items() if 'infaisable' not in n for s in range(5)]
    if suite == 'explain':
        return [(c, i, 10, s, True) for c in ('highs', 'choco-guided', 'cpsat') for n, i in instances.items()
                if 'infaisable' in n for s in range(3)]
    if suite == 'scale':
        instances = [generate(pool, n, 2000 + i, **a) for i, (n, a) in enumerate(SCALE.items())]
        return [(c, i, 30, s, False) for c in ('highs', 'highs-lns', 'choco-lns', 'choco-lns-s60')
                for i in instances for s in range(2)]
    if suite == 'families':
        jobs = []
        for size, seed, limit, configs, seeds in (('7j-3r-500', 1003, 10, ('highs', 'highs-lns', 'choco-lns'), 3),
                                                  ('7j-1r-100', 1000, 30, ('highs', 'choco-guided', 'cpsat'), 1)):
            full = generate(pool, f'{size} tout', seed, **REAL[size])
            variants = [full]
            for family in FAMILIES:
                variants.append(dict(without(full, family), name=f'{size} sans {family}'))
            variants.append(dict(v1_only(full), name=f'{size} V1 seule'))
            jobs += [(c, i, limit, s, False) for c in configs for i in variants for s in range(seeds)]
        return jobs
    raise ValueError(suite)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('suites', nargs='*', default=['real', 'minizinc', 'explain', 'scale', 'families', 'stop', 'stop-v1'])
    parser.add_argument('--jobs', type=int, default=6)
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    pool = load_pool()
    for suite in args.suites:
        jobs = jobs_of(suite, pool)
        random.Random(0).shuffle(jobs)  # so that a slow moment of the machine does not hit one solver only
        start = time.time()
        with ThreadPoolExecutor(args.jobs) as workers, open(RESULTS / f'{suite}.jsonl', 'w') as out:
            for result in workers.map(lambda j: run(*j[:5], stop=j[5] if len(j) > 5 else None), jobs):
                out.write(json.dumps(result, ensure_ascii=False) + '\n')
                out.flush()
        print(f'{suite}: {len(jobs)} runs in {time.time() - start:.0f} s', flush=True)


if __name__ == '__main__':
    main()
