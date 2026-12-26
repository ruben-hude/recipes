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
3. Request a proposal: nothing is written yet.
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
returns `FEASIBLE`.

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

Choco-Solver. It offers global constraints for the variety rules, leaves room for more
complex constraints later, and gives direct control over the search strategy, which the
random recipe selection relies on. HiGHS was the other candidate: its random seed does not
guarantee varied menus.

Search strategy:
- slot selection: smallest domain first;
- recipe selection: random value in the domain, using `limits.seed`;
- stop when the objective is at most `objective.stop_at`, when optimality is proven, or at
  the time limit.

    Search.intVarSearch(new FirstFail(model), new IntDomainRandom(seed), x)

The Choco backend itself is not implemented yet.
