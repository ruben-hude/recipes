from abc import ABC, abstractmethod

from django.conf import settings
from django.utils.module_loading import import_string


class SolverUnavailable(Exception):
    pass


class SolverBackend(ABC):
    """Implements the JSON contract: receives an instance dict, returns a solution dict (menu-solver-contract §3)."""

    @abstractmethod
    def solve(self, instance):
        raise NotImplementedError


def get_backend():
    path = getattr(settings, 'MEAL_PLANNER_SOLVER_BACKEND', None)
    if not path:
        return None
    return import_string(path)()
