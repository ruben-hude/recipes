import json
import logging
import os
import subprocess
from pathlib import Path

from django.conf import settings

from cookbook.helper.menu_planner.backends.base import SolverBackend, SolverUnavailable
from cookbook.helper.menu_planner.contract import validate_instance

logger = logging.getLogger(__name__)

# the solver enforces the time limit itself: the margin covers a slow JVM start and a last long propagation
TIMEOUT_MARGIN_S = 5
JAVA_OPTIONS = ['-Xmx512m', '-XX:+UseSerialGC']
FORWARDED_ENV = ('PATH', 'JAVA_HOME')


class ChocoBackend(SolverBackend):
    """Runs the Choco-Solver program of solver/ in a subprocess: instance on stdin, solution on stdout."""

    def solve(self, instance):
        validate_instance(instance)
        jar = Path(settings.MEAL_PLANNER_SOLVER_JAR)
        if not jar.is_file():
            logger.error('Meal plan solver not found at %s, build it with "./mvnw package" in solver/', jar)
            raise SolverUnavailable('the meal plan solver is not installed')

        timeout = instance['limits']['time_limit_ms'] / 1000 + TIMEOUT_MARGIN_S
        try:
            process = subprocess.run(
                [settings.MEAL_PLANNER_SOLVER_JAVA, *JAVA_OPTIONS, '-jar', str(jar)],
                input=json.dumps(instance).encode(), capture_output=True, timeout=timeout,
                env={name: os.environ[name] for name in FORWARDED_ENV if name in os.environ})
        except subprocess.TimeoutExpired:
            logger.error('Meal plan solver killed after %s s', timeout)
            raise SolverUnavailable('the meal plan solver did not answer in time')
        except OSError as error:
            logger.error('Meal plan solver could not be started: %s', error)
            raise SolverUnavailable('the meal plan solver could not be started')

        stderr = process.stderr.decode(errors='replace')[-2000:]
        if process.returncode != 0:
            logger.error('Meal plan solver exited with code %s: %s', process.returncode, stderr)
            raise SolverUnavailable('the meal plan solver failed')
        try:
            solution = json.loads(process.stdout)
        except ValueError:
            logger.error('Meal plan solver returned invalid JSON: %s', stderr)
            raise SolverUnavailable('the meal plan solver returned an invalid answer')
        if isinstance(solution, dict) and solution.get('status') == 'ERROR':
            logger.error('Meal plan solver error %s: %s', solution.get('error'), stderr)
        return solution
