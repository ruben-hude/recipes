package dev.tandoor.menusolver;

import java.util.List;

/** Solver answer. Null fields are left out of the JSON output. */
record Solution(String schemaVersion, String requestId, Status status, List<Assignment> assignments,
                Objective objective, List<Deviation> deviations, Proven proven, Failure error, Stats stats) {

    enum Status { OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, ERROR }

    record Assignment(String slot, int recipe) {
    }

    record Objective(long nutrition) {
    }

    record Deviation(String range, long under, long over) {
    }

    record Proven(boolean nutrition) {
    }

    record Failure(String code, String message) {
    }

    record Stats(String solver, String solverVersion, long wallTimeMs, long solutionsFound, int threads, long seed) {
    }
}
