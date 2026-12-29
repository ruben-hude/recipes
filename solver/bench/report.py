"""Summarise results/*.jsonl as Markdown tables: python report.py [suite ...]."""
import collections
import itertools
import json
import statistics
import sys

from bench import RESULTS


def load(suite):
    path = RESULTS / f'{suite}.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def table(header, rows):
    print('| ' + ' | '.join(header) + ' |\n|' + '---|' * len(header))
    for row in rows:
        print('| ' + ' | '.join(str(c) for c in row) + ' |')
    print()


def best_known(runs):
    best = {}
    for r in runs:
        if r['value'] is not None:
            best[r['instance']] = min(best.get(r['instance'], r['value']), r['value'])
    return best


def gap(value, best):
    return 100 * (value - best) / max(1, best)


def at(run, t):
    """Best value known t seconds after the start."""
    return min((v for when, v in run['trajectory'] if when <= t), default=None)


def diversity(runs):
    """Mean share of recipes that differ between the menus of two seeds (0: same recipes, 1: none in common)."""
    menus = [{r for r, _ in run['menu']} for run in runs if run['menu']]
    pairs = [1 - len(a & b) / len(a | b) for a, b in itertools.combinations(menus, 2)]
    return statistics.mean(pairs) if pairs else None


def fmt(value, digits=0, unit=''):
    return '–' if value is None else f'{value:.{digits}f}{unit}'


def anytime(runs, best):
    feasible = [r for r in runs if r['instance'] in best]
    groups = collections.defaultdict(list)
    for r in feasible:
        groups[r['config']].append(r)
    rows = []
    for config, group in groups.items():
        solved = [r for r in group if r['value'] is not None]
        first = [r['trajectory'][0][0] for r in solved if r['trajectory']]
        gaps = {t: [gap(v, best[r['instance']]) for r in group if (v := at(r, t)) is not None] for t in (2, 5, 12)}
        per_instance = collections.defaultdict(list)
        for r in solved:
            per_instance[r['instance']].append(r)
        varied = [d for g in per_instance.values() if (d := diversity(g)) is not None]
        rows.append([config, f'{len(solved)}/{len(group)}', fmt(statistics.median(first) if first else None, 1),
                     fmt(max(first, default=None), 1),
                     *(fmt(statistics.median(g) if g else None, 0, ' %') + (f' ({len(g)})' if len(g) < len(group) else '') for g in gaps.values()),
                     fmt(max(gaps[12], default=None), 0, ' %'),
                     fmt(statistics.mean(varied) if varied else None, 2), sum(r['status'] == 'OPTIMAL' for r in group),
                     max(r['memory_mb'] for r in group), max(r['wall_s'] for r in group),
                     sum(r['invalid'] for r in group), sum('error' in r for r in group)])
    rows.sort(key=lambda r: (-int(r[1].split('/')[0]) / int(r[1].split('/')[1]), r[0]))
    table(['config', 'menu valide', '1er menu s (méd.)', '(max)', 'écart 2 s', 'écart 5 s', 'écart fin', 'écart fin max',
           'variété', 'optimal', 'Mo max', 'durée max s', 'invalides', 'erreurs'], rows)


def matrix(runs, best):
    configs = sorted({r['config'] for r in runs})
    rows = []
    for name in dict.fromkeys(sorted(r['instance'] for r in runs)):
        row = [name, best.get(name, '–')]
        for c in configs:
            group = [r for r in runs if r['config'] == c and r['instance'] == name]
            values = [r['value'] for r in group if r['value'] is not None]
            if values:
                proof = sum(r['status'] == 'OPTIMAL' for r in group)
                cell = f'+{gap(statistics.median(values), best[name]):.0f} %' + (f' ({len(values)}/{len(group)})' if len(values) < len(group) else '')
                if proof:
                    cell += f" opt {statistics.median(r['wall_s'] for r in group if r['status'] == 'OPTIMAL'):.0f}s"
            else:
                kinds = collections.Counter('erreur' if 'error' in r else r['status'] for r in group)
                cell = ', '.join(k for k, _ in kinds.most_common()) + (f" {statistics.median(r['wall_s'] for r in group):.1f}s" if 'INFEASIBLE' in kinds else '')
            row.append(cell)
        rows.append(row)
    table(['instance', 'meilleur', *configs], rows)


def main():
    suites = sys.argv[1:] or ['real', 'minizinc', 'explain', 'scale', 'families', 'stop', 'stop-v1']
    reference = best_known(load('real') + load('minizinc'))
    for suite in suites:
        runs = load(suite)
        if not runs:
            continue
        print(f'## {suite} ({len(runs)} runs)\n')
        if suite == 'explain':
            best = {}
            for r in runs:
                if r['value'] is not None:
                    best[r['instance']] = max(best.get(r['instance'], 0), r['value'])
            table(['instance', 'config', 'priorité gardée', 'meilleure', 'statuts', 'durée s'],
                  [[i, c, [r['value'] for r in g], best.get(i), [r['status'] for r in g], [r['wall_s'] for r in g]]
                   for (i, c), g in ((k, list(v)) for k, v in itertools.groupby(
                       sorted(runs, key=lambda r: (r['instance'], r['config'])), key=lambda r: (r['instance'], r['config'])))])
            continue
        if suite.startswith('stop'):
            local = reference if suite == 'stop' else best_known(runs)
            groups = {}
            for r in runs:
                groups.setdefault(r['config'], {}).setdefault(r['instance'], []).append(r)
            rows = []
            for config, by_instance in groups.items():
                mine = [r for g in by_instance.values() for r in g]
                times = [r['reached_s'] for r in mine if 'reached_s' in r]
                # only the instances where every seed got there: elsewhere the time limit decided
                varied = [diversity(g) for g in by_instance.values() if all('reached_s' in r for r in g)]
                rows.append([config, f'{len(times)}/{len(mine)}', fmt(statistics.median(times) if times else None, 1),
                             fmt(max(times, default=None), 1), fmt(statistics.mean(varied) if varied else None, 2), len(varied),
                             fmt(statistics.median(gap(r['value'], local[r['instance']]) for r in mine if r['value']), 0, ' %')])
            table(['config', 'seuil atteint', 'temps s (méd.)', '(max)', 'variété', 'sur n instances', 'objectif / meilleur connu'], rows)
            names = sorted({r['instance'] for r in runs})
            table(['instance', *groups], [[n, *(f"{sum('reached_s' in r for r in g[n])}/{len(g[n])}, {fmt(diversity(g[n]), 2)}"
                                                for g in groups.values())] for n in names])
            continue
        best = reference if suite in ('real', 'minizinc') else best_known(runs)
        if suite in ('real', 'minizinc'):
            anytime(runs, best)
        matrix(runs, best)
        if suite == 'scale':
            table(['instance', 'config', 'Mo', 'construction s', '1er menu s', 'erreur'],
                  [[r['instance'], r['config'], r['memory_mb'], r.get('build_s', '–'),
                    r['trajectory'][0][0] if r['trajectory'] else '–', r.get('error', '')[:60].replace('\n', ' ')]
                   for r in sorted(runs, key=lambda r: (r['instance'], r['config'])) if r['seed'] == 0])
        if suite == 'minizinc':
            table(['instance', *sorted({r['config'] for r in runs if 'mzn' in r['config']})],
                  [[n, *(fmt(next((r.get('flatTime') for r in runs if r['config'] == c and r['instance'] == n), None), 1)
                         for c in sorted({r['config'] for r in runs if 'mzn' in r['config']}))]
                   for n in sorted({r['instance'] for r in runs})])


if __name__ == '__main__':
    main()
