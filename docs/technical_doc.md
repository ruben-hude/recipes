# Meal Plan Solver - Technical Description

## Summary

Add an automatic meal plan generator that selects recipes for a chosen period while
respecting user constraints: keyword filters, nutrition ranges, variety rules and
meals that are already planned.

The existing Auto Planner (`POST /api/auto-plan/`, random selection) remains unchanged.
The solver is a separate endpoint and dialog.

## Goals

**Goals**
- Plan a horizon of at most 14 days.
- Filter recipes by keywords (include/exclude, AND/OR, keyword tree descendants),
  with scope: all slots, a meal type or a day (useful to separate breakfast, lunch 
  and dinner depending on the recipy).
- Enforce nutrition targets as `[min, max]` ranges per nutrient, per day or over the
  whole period (ideally both).
- Account for already planned meals: they are fixed and count in nutrition totals.

**Later goals**
- Variable servings per meal, budget constraints, shopping-list optimisation.
- Enforce variety rules: maximum repetition, minimum gap between occurrences, optional
  recency filter based on cooking history, and keyword-based meal counts.
- Report why a plan is infeasible or which targets are exceeded.
- Choose solutions based on user taste, cooking and other various user preference
- Manage expiration dates to use ingredients from the pantry before they expire.

## User flow

1. Choose period, meal types and servings.
2. Add filters (keywords with scope) and nutrition ranges (day or period, soft or hard).
3. Request a proposal: nothing is written in the menu yet.
4. Review the grid: recipes, totals, deviations and warnings. Lock or replace
   individual meals.
5. Apply: only the generated assignments are persisted, optionally adding recipes to
   the shopping list.

## Problem model

The solver sees a grid of meal slots (day × meal type). Each free slot has a finite
domain of allowed recipes after filtering. A recipe takes part in the model only if
its nutrition values are known for every targeted nutrient; recipes with missing
values are excluded from the pool. Nutrition values are computed per serving and
scaled per slot according to its servings.

Meals already planned in the period are fixed slots and count in daily and period
totals. A slot already occupied is not filled again. Existing meals without a recipe
or without nutrition values count as 0 and produce a warning.

User constraints map to:
- **Filters** → domain reduction before solving.
- **Nutrition ranges** → soft by default (each excess is penalised, weighted so
  calories and grams remain comparable) or hard. A hard range is a strict constraint.
- **Variety** → `max_repeat` (default 1, all slots including fixed ones),
  `min_gap_days` (a recipe cannot return within fewer than N days), `keyword_count`
  (number of meals matching a keyword set within a scope).
- **Existing/locked meals** → fixed slots, counted in totals.

Objective: minimise weighted nutrition deviations. There is no random term in the model:
variety between proposals comes from the solver's search strategy, which picks recipes in
random order from a seed. Search stops as soon as the objective reaches `stop_at` (an
average deviation of about 1% per soft range), otherwise it continues to the optimum or
the time limit. Without this threshold, tight ranges would nearly always lead to the same
menu. Django draws a new seed for each request unless the client sends one, and returns it
in the response. A seed reproduces a menu only with the same solver version and thread
count, and if the time limit is not reached. Later criteria (rating, cooking recency,
budget...) will be added to the same weighted sum, not ranked lexicographically.

Diagnostics:
- Before solving: detect empty domains (slot + filter responsible) and obvious
  feasibility failures.
- After solving: list violated soft ranges with their deviation.
- On infeasibility: fall back by relaxing hard constraints to identify the culprits.

## Architecture

Two endpoints:
- `POST /api/meal-plan-solver/` proposes a menu and writes nothing.
- `POST /api/meal-plan-solver/apply/` persists the assignments sent by the client
  without recomputation, optionally creating shopping-list entries (later feature).

Django owns the recipe world: space scoping, permissions (same as the Auto Planner),
pool selection, keyword filtering, nutrition computation and scaling, diagnostics,
and validation. The solver receives a language-independent JSON **instance** and
returns a JSON **solution**.

Instance (summary): horizon, candidate tables of integer nutrition values per slot
type, slots with either a fixed recipe or a domain, fixed meal contributions, nutrition
ranges, variety/count constraints, stop threshold (`objective.stop_at`), limits
(time, threads, seed, max integer).

Solution (summary): status (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, `ERROR`),
assignments, objective value, deviations, proof flag, optional lower bound or
explanation, and statistics. A search stopped by the threshold before optimality is proven
returns `FEASIBLE`. The solver will be configured in a way that it sets some variables
randomly and so that it will usually stops before an optimal solution. This make each run
give a different solution.

Key principles:
- Solver-agnostic contract: in-process Python backend or external process/service,
  same JSON schema (stdin/stdout for subprocesses). Capabilities are negotiated
  (`schema_version`, `max_int`, supported modes).
- Django does not trust the solver: every solution is fully re-verified (assignment
  domains, fixed slots, variety, hard ranges, recomputed totals, deviations and
  objective) before being shown. A mismatch is a backend bug.
- Guardrails: period > 14 days rejected, caps on constraints/pool/time, all IDs
  scoped to the current space, subprocess runs with minimal privileges and no network
  access, no recipe names or personal data in the instance.
- Synchronous mode with a time limit in v1; asynchronous execution can be revisited
  if a worker is available.

Proposed Django module layout:

    cookbook/helper/menu_planner/
      schema.py      # API serializers and constraint type registry
      candidates.py  # recipe pool, filters, nutrition matrix
      model.py       # intermediate problem representation
      compiler.py    # constraints -> domains and linear expressions
      service.py     # validate -> candidates -> compile -> solve -> format
      backends/      # SolverBackend interface + implementations

## Solver choice

**Choco-Solver**, compared with HiGHS on the complete model (V1 and every later goal: variable servings, budget, taste,
shopping list, expiry dates, explanation of infeasible requests). The mathematical comparison is in
`modele_solveur.typ` and the benchmark in `solver/bench/`.

**Expressiveness does not decide.** Every constraint can be written for both solvers. The difference is in the search.

**Setting.** 10 feasible instances of 7 or 14 days, 1 or 3 meals a day, 100 to 2,000 real recipes; stock, expiry dates,
ratings and cooking history are generated. 10 s, 1 thread. Every menu is checked by code independent of the solvers.
LNS (large neighbourhood search) frees a few meals of a complete menu, solves them again and keeps improvements.

Stopping at the first menu whose average nutrition deviation is below 1% (3 seeds for V1, 5 for the complete model):

| Search | V1: threshold reached | V1: median time | Complete: threshold reached | Complete: median time | Variety (complete) |
|---|---|---|---|---|---|
| Choco, random (current backend) | 2/30 | 4.3 s | 0/50 | - | - |
| Choco, random + LNS | 21/30 | 1.6 s | 25/50 | 3.0 s | 0.82 |
| Choco, best of 40 random draws + LNS | 21/30 | 0.8 s | 28/50 | 1.2 s | 0.79 |
| HiGHS + LNS | 21/30 | 0.3 s | 22/50 | 2.7 s | 0.82 |
| HiGHS alone | 3/30 | 7.9 s | not measured | - | - |

Variety is the share of recipes that differ between two seeds, on the instances where every seed reached the threshold.
On V1, HiGHS proved that the 9 runs missed by every LNS cannot reach the threshold: these three instances have one meal
a day.

Using the full 10 s on the complete model, the median gap to the best menu found by any run is 2% for Choco + LNS, 22% for
HiGHS + LNS and 310% for random Choco. HiGHS alone finds a menu in 3 runs out of 20.

**Why Choco**
- best menus on the complete model, and the least affected by the shopping list, which slows HiGHS down the most;
- infeasible requests detected in about 1 s (3 to 5 s for HiGHS), and explained in about 1 s (2 to 12 s);
- the random draw of recipes is part of the search, and the backend already exists.

**What speaks for HiGHS**
- with the 1% threshold the advantage of Choco is small, and on V1 HiGHS + LNS is the fastest;
- no JVM: `highspy` installs on the Alpine / Python 3.14 image and needs about 100 MB, against 330 MB for Choco;
- it proves optimality on small instances, and HiGHS + LNS still works with 20,000 recipes and 28 days, where Choco
  runs out of 1.5 GB of memory. The current limits are 2,000 recipes and 14 days.

**Next step, not implemented:** keep the random search below for the first menu and to prove infeasibility, then
improve that menu with LNS until the threshold. Random search alone rarely reaches it, even on V1. When the threshold is out of
reach, LNS converges to nearly the same menu for every seed: another stop rule is needed there, such as a limit on the
time without improvement.

**Limits of the benchmark.** One laptop, six runs in parallel. The best known menus are not proven optimal. The
Choco model of the benchmark is not the one of the backend: it has a dedicated propagator for the shopping list.
MiniZinc is not a shortcut at this size: compiling the model takes up to 28 s, over 60 s for HiGHS, and its results reflect
the translation as much as the solver. OR-Tools CP-SAT, used as a reference, found a menu on one instance out of 10.

Current search strategy:
- slot selection: smallest domain first;
- recipe selection: random value in the domain, using `limits.seed`;
- stop when the objective is at most `objective.stop_at`, when optimality is proven, or at
  the time limit.

    Search.intVarSearch(new FirstFail(model), new IntDomainRandom(seed), x)

### Implementation

- `solver/`: Java program (Java 21, Maven, Choco 6). It reads an instance on stdin and writes the solution on stdout.
  Build and test it with `./mvnw verify`.
- `cookbook/helper/menu_planner/backends/choco.py`: starts one process per request with a minimal environment, a memory
  limit and a timeout. Enabled by `MEAL_PLANNER_SOLVER_BACKEND` (see the configuration documentation).
- `max_repeat`, `min_gap` and `count` are supported, fixed slots included.
- `OPTIMAL` is only returned when the search is complete or the objective is 0. A menu that is good but not proven
  optimal is the expected result: it is what keeps proposals varied from week to week.
- `cookbook/tests/other/test_menu_planner_choco.py` compares the backend with a brute force on small random instances.
  These tests are skipped when the jar is not built, except in the CI.
- The process is not isolated from the network; it never opens a connection.
