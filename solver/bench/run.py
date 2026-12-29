"""Run one solver configuration on one instance, with a firm deadline and an independent evaluation of every menu."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import to_minizinc
from instance import CACHE, good_enough, kept_priority, objective, subsample

HERE = Path(__file__).parent
PYTHON = os.getenv('MENU_BENCH_PYTHON', str(CACHE / 'venv/bin/python'))
MINIZINC = os.getenv('MENU_BENCH_MINIZINC', str(CACHE / 'minizinc/bin/minizinc'))
GRACE_S = 2
COMPILE_LIMIT_S = 60

# name -> (family, extra arguments, recipes kept per slot)
CONFIGS = {
    'highs': ('highs', [], None),
    'highs-strong': ('highs', ['--strong'], None),
    'highs-perturb': ('highs', ['--perturb', '1'], None),
    'highs-s60': ('highs', [], 60),
    'highs-s25': ('highs', [], 25),
    'highs-lns': ('highs', ['--lns'], None),
    'cpsat': ('cpsat', [], None),
    'choco-random': ('choco', ['--search', 'random'], None),
    'choco-guided': ('choco', ['--search', 'guided'], None),
    'choco-lns': ('choco', ['--search', 'lns'], None),
    'choco-lns-blind': ('choco', ['--search', 'lns', '--draws', '1'], None),
    'choco-lns-s60': ('choco', ['--search', 'lns'], 60),
    'mzn-highs': ('mzn', ['--solver', 'highs'], None),
    'mzn-choco': ('mzn', ['--solver', 'org.choco.choco', '-f'], None),
    'mzn-cpsat': ('mzn', ['--solver', 'cp-sat'], None),
    'mzn-chuffed': ('mzn', ['--solver', 'chuffed', '-f'], None),
}


def command(config, path, inst, limit, seed, explain, threads, folder):
    family, extra, _ = CONFIGS[config]
    if family == 'highs':
        return [PYTHON, str(HERE / 'highs_solver.py'), path, '--time', str(limit), '--seed', str(seed),
                '--threads', str(threads), *extra, *(['--explain'] if explain else [])]
    if family == 'cpsat':
        return [PYTHON, str(HERE / 'cpsat_solver.py'), path, '--time', str(limit), '--seed', str(seed),
                '--threads', str(threads), *extra, *(['--explain'] if explain else [])]
    if family == 'choco':
        return ['java', '-Xmx1500m', '-XX:+UseSerialGC', '-jar', str(HERE / 'choco/target/menu-bench.jar'), path,
                '--time', str(limit), '--seed', str(seed), '--explain', str(int(explain)), *extra]
    data = Path(folder) / 'data.dzn'
    data.write_text(to_minizinc.convert(inst, explain, 'indomain_min' if 'chuffed' in extra else 'indomain_random'))
    # the free search of CP-SAT needs several workers: with one thread it follows its default strategy
    return [MINIZINC, *extra, '--intermediate', '--json-stream', '--output-time', '--random-seed', str(seed),
            '--solver-time-limit', str(int(1000 * limit)), '-p', str(threads), '--statistics', str(HERE / 'menu.mzn'), str(data)]


def peak_memory(group, peak, stop):
    """Memory of the whole process group in MB, sampled: MiniZinc starts its solvers as children."""
    page = os.sysconf('SC_PAGE_SIZE')
    while not stop.wait(0.1):
        total = 0
        for stat in Path('/proc').glob('[0-9]*/stat'):
            try:
                fields = stat.read_text().rsplit(')', 1)[1].split()
            except OSError:
                continue
            if int(fields[2]) == group:
                total += int(fields[21]) * page
        peak[0] = max(peak[0], total >> 20)


def run(config, inst, limit=10, seed=0, explain=False, threads=1, stop=None):
    """The time starts before the process does: starting the JVM or Python counts.

    MiniZinc is the exception: its compilation has its own limit, and the times below start after it.
    With `stop`, the solver is stopped at the first menu whose nutrition deviates by less than this share on average.
    """
    if CONFIGS[config][2]:
        inst = subsample(inst, CONFIGS[config][2], seed)
    with tempfile.TemporaryDirectory(dir=os.getenv('MENU_BENCH_TMP')) as folder:
        path = str(Path(folder) / 'instance.json')
        Path(path).write_text(json.dumps(inst))
        args = command(config, path, inst, limit, seed, explain, threads, folder)
        env = dict(os.environ, MZN_SOLVER_PATH=str(CACHE / 'choco'))
        lines, peak, done, reached = [], [0], threading.Event(), []
        start = time.perf_counter()
        with open(Path(folder) / 'stderr', 'w+') as errors:
            process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors, text=True, env=env, start_new_session=True)

            def read():
                for line in process.stdout:
                    lines.append((time.perf_counter() - start, line))
                    if stop is not None and '"menu"' in line:
                        menu = json.loads(line).get('menu')
                        if menu and all(menu) and good_enough(inst, menu, stop):
                            reached.append(lines[-1][0])
                            process.kill()
                            return

            reader = threading.Thread(target=read)
            memory = threading.Thread(target=peak_memory, args=(process.pid, peak, done))
            reader.start()
            memory.start()
            killed = False
            try:
                process.wait(limit + GRACE_S + (COMPILE_LIMIT_S if CONFIGS[config][0] == 'mzn' else 0))
            except subprocess.TimeoutExpired:
                killed = True
            wall = time.perf_counter() - start
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            done.set()
            memory.join()
            reader.join()
            errors.seek(0)
            stderr = errors.read()[-600:]
    result = {'config': config, 'instance': inst['name'], 'seed': seed, 'limit': limit, 'status': 'UNKNOWN',
              'killed': killed, 'wall_s': round(wall, 2), 'memory_mb': peak[0], 'trajectory': [], 'menu': None,
              'invalid': 0}
    if reached:
        result['reached_s'] = round(reached[0], 3)
    elif process.returncode and not killed:
        result['error'] = stderr or f'exit code {process.returncode}'
    elif not reached and 'xception' in stderr + ''.join(line for _, line in lines if 'menu' not in line):
        result['error'] = 'solver exception (exit code 0): ' + stderr
    best = None
    for t, line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        menu = message.get('menu')
        t -= result.get('flatTime', 0)
        kind = message.get('type')
        if kind == 'solution':
            menu = to_minizinc.menu(json.loads(message['output']['default']), inst)
        elif kind == 'statistics':
            for key in ('flatTime', 'objectiveBound', 'solveTime'):
                if key in message['statistics']:
                    result[key] = message['statistics'][key]
        elif kind == 'error':
            result['error'] = message.get('message', '')[:600]
        elif kind == 'status':
            result['status'] = {'OPTIMAL_SOLUTION': 'OPTIMAL', 'UNSATISFIABLE': 'INFEASIBLE'}.get(message['status'], 'UNKNOWN')
        elif 'status' in message:
            result['status'] = message['status']
            result.update({k: message[k] for k in ('build_s', 'bound', 'size', 'claimed', 'nodes') if k in message})
        if menu and all(menu):
            value = kept_priority(inst, menu) if explain else objective(inst, menu)
            if value is None:
                result['invalid'] += 1
            elif best is None or (value > best if explain else value < best):
                best = value
                result['menu'] = menu
                if t <= limit + GRACE_S:
                    result['trajectory'].append([round(t, 3), value])
    result['wall_s'] = round(wall - result.get('flatTime', 0), 2)
    result['value'] = best
    if best is not None and result['status'] == 'UNKNOWN':
        result['status'] = 'FEASIBLE'
    return result


if __name__ == '__main__':
    config, path, limit = sys.argv[1], sys.argv[2], float(sys.argv[3])
    found = run(config, json.loads(Path(path).read_text()), limit, *map(int, sys.argv[4:5]))
    found['trajectory'] = found['trajectory'][:2] + found['trajectory'][-2:]
    print({k: v for k, v in found.items() if k != 'menu'})
