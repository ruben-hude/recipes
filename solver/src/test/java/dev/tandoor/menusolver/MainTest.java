package dev.tandoor.menusolver;

import dev.tandoor.menusolver.Solution.Status;
import org.junit.jupiter.api.Test;

import java.io.StringReader;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class MainTest {

    /** Instance with one nutrient and one table; slot ids are s0, s1... in the order of the slots. */
    private static final class Builder {
        int horizon = 1;
        long timeLimitMs = 5000;
        long seed = 1;
        String values = "[0,0,0,0]";
        String slots = "";
        String offsets = null;
        String ranges = "";
        String constraints = "";
        long stopAt = 0;
        private int slotCount = 0;

        Builder horizon(int days) {
            horizon = days;
            return this;
        }

        Builder values(int... recipes) {
            values = java.util.Arrays.toString(recipes);
            return this;
        }

        Builder free(int day, int... domain) {
            return slot(day, "\"domain\":" + java.util.Arrays.toString(domain));
        }

        Builder fixed(int day, int recipe) {
            return slot(day, "\"fixed\":" + recipe);
        }

        private Builder slot(int day, String choice) {
            slots += (slots.isEmpty() ? "" : ",")
                    + "{\"id\":\"s%d\",\"day\":%d,\"table\":\"t0\",%s}".formatted(slotCount++, day, choice);
            return this;
        }

        /** @param day null for the whole plan */
        Builder range(Integer day, Long lo, Long hi, Long weight) {
            String scope = day == null ? "{\"kind\":\"plan\"}" : "{\"kind\":\"day\",\"day\":" + day + "}";
            ranges += (ranges.isEmpty() ? "" : ",")
                    + "{\"id\":\"r%d\",\"nutrient\":0,\"scope\":%s,\"lo\":%s,\"hi\":%s,\"weight\":%s}"
                    .formatted(ranges.length(), scope, lo, hi, weight);
            return this;
        }

        Builder constraint(String json) {
            constraints += (constraints.isEmpty() ? "" : ",") + json.replace('\'', '"');
            return this;
        }

        Builder offsets(String json) {
            offsets = json;
            return this;
        }

        Builder seed(long value) {
            seed = value;
            return this;
        }

        Builder stopAt(long value) {
            stopAt = value;
            return this;
        }

        Builder timeLimitMs(long value) {
            timeLimitMs = value;
            return this;
        }

        String json() {
            String days = offsets != null ? offsets : "[" + "[0],".repeat(horizon - 1) + "[0]]";
            return ("{\"schema_version\":\"2.0\",\"request_id\":\"q\",\"limits\":{\"time_limit_ms\":%d,\"threads\":1,"
                    + "\"seed\":%d,\"max_int\":2147483647},\"horizon_days\":%d,\"nutrients\":[{}],"
                    + "\"tables\":[{\"id\":\"t0\",\"values\":[%s]}],\"slots\":[%s],\"day_offsets\":%s,"
                    + "\"ranges\":[%s],\"constraints\":[%s],\"objective\":{\"stop_at\":%d}}")
                    .formatted(timeLimitMs, seed, horizon, values, slots, days, ranges, constraints, stopAt);
        }

        Solution solve() {
            return run(json());
        }
    }

    private static Solution run(String json) {
        return Main.GSON.fromJson(Main.run(new StringReader(json), System.nanoTime()), Solution.class);
    }

    private static List<Integer> recipes(Solution solution) {
        return solution.assignments().stream().map(Solution.Assignment::recipe).toList();
    }

    @Test
    void softRangePicksTheClosestRecipe() {
        Solution s = new Builder().values(10, 40, 70).free(0, 0, 1, 2).range(0, 45L, 50L, 3L).solve();
        assertEquals(Status.OPTIMAL, s.status());
        assertEquals(List.of(1), recipes(s));
        assertEquals(15, s.objective().nutrition());
        assertEquals(List.of(new Solution.Deviation("r0", 5, 0)), s.deviations());
        assertTrue(s.proven().nutrition());
        assertEquals("6.0.5", s.stats().solverVersion());
    }

    @Test
    void hardRangeIsRespectedOrInfeasible() {
        Builder b = new Builder().values(10, 40, 70).free(0, 0, 1, 2);
        assertEquals(List.of(2), recipes(b.range(0, 50L, null, null).solve()));
        assertEquals(Status.INFEASIBLE, b.range(0, null, 60L, null).solve().status());
        // bounds that do not fit in 32 bits
        assertEquals(Status.OPTIMAL, new Builder().free(0, 0).range(0, null, 1L << 40, null).solve().status());
        assertEquals(Status.INFEASIBLE, new Builder().free(0, 0).range(0, 1L << 40, null, null).solve().status());
    }

    @Test
    void planRangeSumsDaysFixedSlotsAndOffsets() {
        Solution s = new Builder().horizon(2).values(10, 40, 70).fixed(0, 0).free(1, 1, 2).offsets("[[5],[7]]")
                .range(null, 92L, 92L, 1L).solve();
        assertEquals(List.of(0, 2), recipes(s));
        assertEquals(0, s.objective().nutrition());
    }

    @Test
    void invertedSoftRangeCountsBothDeviations() {
        Solution s = new Builder().values(10).free(0, 0).range(0, 15L, 8L, 1L).solve();
        assertEquals(List.of(new Solution.Deviation("r0", 5, 2)), s.deviations());
        assertEquals(7, s.objective().nutrition());
    }

    @Test
    void maxRepeatCountsFixedSlots() {
        String once = "{'kind':'max_repeat','max':1}";
        String twice = "{'kind':'max_repeat','max':2}";
        assertEquals(List.of(0, 1), recipes(new Builder().fixed(0, 0).free(0, 0, 1).constraint(once).solve()));
        assertEquals(Status.INFEASIBLE, new Builder().fixed(0, 0).fixed(0, 0).constraint(once).solve().status());
        assertEquals(List.of(0, 0, 1),
                recipes(new Builder().fixed(0, 0).fixed(0, 0).free(0, 0, 1).constraint(twice).solve()));
        assertEquals(Status.INFEASIBLE,
                new Builder().fixed(0, 0).fixed(0, 0).free(0, 0).constraint(twice).solve().status());
    }

    @Test
    void minGapAllowsARecipeAgainAfterTheGap() {
        String gap = "{'kind':'min_gap','days':2}";
        assertEquals(Status.INFEASIBLE,
                new Builder().horizon(3).fixed(0, 0).free(1, 0).constraint(gap).solve().status());
        assertEquals(List.of(0, 0),
                recipes(new Builder().horizon(3).fixed(0, 0).free(2, 0).constraint(gap).solve()));
        // gap longer than the horizon
        assertEquals(Status.INFEASIBLE, new Builder().horizon(3).fixed(0, 0).free(2, 0)
                .constraint("{'kind':'min_gap','days':9}").solve().status());
    }

    @Test
    void countBoundsTheMatchingSlots() {
        String rule = "{'kind':'count','id':'k','slots':['s0','s1','s2'],'recipes':[0,1],'min':%s,'max':%s}";
        Builder atLeast = new Builder().fixed(0, 0).free(0, 1, 2).free(0, 3);
        assertEquals(List.of(0, 1, 3), recipes(atLeast.constraint(rule.formatted(2, null)).solve()));
        Builder atMost = new Builder().fixed(0, 0).free(0, 1, 2).free(0, 3);
        assertEquals(List.of(0, 2, 3), recipes(atMost.constraint(rule.formatted(null, 1)).solve()));
        Builder tooMany = new Builder().fixed(0, 0).free(0, 1, 2).free(0, 3);
        assertEquals(Status.INFEASIBLE, tooMany.constraint(rule.formatted(4, null)).solve().status());
        // a slot listed twice counts twice
        assertEquals(Status.INFEASIBLE, new Builder().fixed(0, 0)
                .constraint("{'kind':'count','id':'k','slots':['s0','s0'],'recipes':[0],'min':null,'max':1}")
                .solve().status());
    }

    @Test
    void thresholdStopsBeforeTheOptimum() {
        Solution s = new Builder().values(10, 40, 70).free(0, 0, 1, 2).range(0, 45L, 45L, 1L).stopAt(1000).solve();
        assertEquals(Status.FEASIBLE, s.status());
        assertFalse(s.proven().nutrition());
        assertEquals(1, s.stats().solutionsFound());
        Solution zero = new Builder().values(45).free(0, 0).range(0, 45L, 45L, 1L).stopAt(1000).solve();
        assertEquals(Status.OPTIMAL, zero.status());
    }

    @Test
    void seedReproducesAMenuAndChangesIt() {
        int[] domain = java.util.stream.IntStream.range(0, 200).toArray();
        Set<List<Integer>> menus = new HashSet<>();
        for (long seed = 0; seed < 5; seed++) {
            Builder b = new Builder().values(new int[200]).free(0, domain).free(0, domain).free(0, domain).seed(seed);
            List<Integer> menu = recipes(b.solve());
            assertEquals(menu, recipes(b.solve()));
            menus.add(menu);
        }
        assertNotEquals(1, menus.size());
    }

    @Test
    void timeLimitWithoutSolutionIsUnknown() {
        // subset sum without solution: odd target, even values, too many combinations to enumerate
        int[] values = java.util.stream.IntStream.range(0, 300).map(i -> 2 * (i * i * 37 % 100_003)).toArray();
        int[] domain = java.util.stream.IntStream.range(0, 300).toArray();
        Builder b = new Builder().values(values).timeLimitMs(200).range(0, 400_001L, 400_001L, null);
        for (int i = 0; i < 8; i++) {
            b.free(0, domain);
        }
        Solution s = b.solve();
        assertEquals(Status.UNKNOWN, s.status());
        assertNull(s.assignments());
    }

    @Test
    void objectiveNearTheIntegerLimit() {
        // the deviations are at most 1000, so the objective goes up to 2_147_483_000
        Solution s = new Builder().values(0, 400, 1000).free(0, 0, 1, 2).range(0, 1000L, null, 2_147_483L).solve();
        assertEquals(List.of(2), recipes(s));
        s = new Builder().values(0, 400, 999).free(0, 0, 1, 2).range(0, 1000L, null, 2_147_483L).solve();
        assertEquals(2_147_483, s.objective().nutrition());
        s = new Builder().values(0, 400, 1000).free(0, 0, 1).range(0, 1000L, null, 2_147_484L).solve();
        assertEquals("INT_OVERFLOW", s.error().code());
    }

    @Test
    void failuresAreReportedInTheAnswer() {
        assertEquals("INVALID_INPUT", run("").error().code());
        assertEquals("INVALID_INPUT", run("{").error().code());
        assertEquals("UNSUPPORTED_VERSION",
                run(new Builder().free(0, 0).json().replace("\"2.0\"", "\"1.0\"")).error().code());
        assertEquals("INTERNAL", run("{\"schema_version\":\"2.0\",\"request_id\":\"q\"}").error().code());
    }
}
