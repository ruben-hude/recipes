from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class Slot:
    """A meal cell of the horizon. Free cells choose a recipe among `allowed`, fixed cells carry `recipe_id`."""
    key: str
    day: int
    meal_type_id: int
    servings: Decimal
    allowed: frozenset = frozenset()
    recipe_id: int | None = None

    @property
    def fixed(self):
        return self.recipe_id is not None


@dataclass
class NutritionTarget:
    id: str
    property_type_id: int
    period: str
    lo: Decimal | None
    hi: Decimal | None
    weight: int
    hard: bool


@dataclass
class CountTarget:
    id: str
    slot_keys: list
    recipe_ids: frozenset
    lo: int | None
    hi: int | None


@dataclass
class Problem:
    request_id: str
    horizon_days: int
    property_type_ids: list
    # per-portion value of each targeted property, None when unknown for that recipe
    recipe_values: dict = field(default_factory=dict)
    slots: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    counts: list = field(default_factory=list)
    max_repeat: int = 1
    min_gap: int | None = None
    # drives the random value selection of the solver
    seed: int = 0
    time_limit_ms: int = 10000
    max_int: int = 2147483647
