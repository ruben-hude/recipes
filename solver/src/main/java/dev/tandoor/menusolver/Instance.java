package dev.tandoor.menusolver;

import java.util.List;

/** Solver instance, as defined by cookbook/helper/menu_planner/contract.py (JSON names are in snake_case). */
record Instance(String schemaVersion, String requestId, Limits limits, int horizonDays, List<Nutrient> nutrients,
                List<Table> tables, List<Slot> slots, int[][] dayOffsets, List<Range> ranges,
                List<ConstraintSpec> constraints, Objective objective) {

    record Limits(long timeLimitMs, int threads, long seed, long maxInt) {
    }

    record Nutrient(String label) {
    }

    /** values[p][r]: contribution of recipe r to nutrient p, servings included. */
    record Table(String id, int[][] values) {
    }

    /** Has either a fixed recipe or a domain. */
    record Slot(String id, int day, String table, Integer fixed, int[] domain) {
        int[] candidates() {
            return fixed != null ? new int[]{fixed} : domain;
        }
    }

    record Scope(String kind, int day) {
    }

    /** A null weight marks a hard range. */
    record Range(String id, int nutrient, Scope scope, Long lo, Long hi, Long weight) {
    }

    /** Union of the constraint kinds: max_repeat (max), min_gap (days), count (id, slots, recipes, min, max). */
    record ConstraintSpec(String kind, String id, Integer days, List<String> slots, int[] recipes, Integer min,
                          Integer max) {
    }

    record Objective(long stopAt) {
    }
}
