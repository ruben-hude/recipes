package dev.tandoor.menubench;

import java.util.List;

/** Instance written by instance.py, which documents the units. */
record Instance(int horizon, int[] portions, List<Slot> slots, int[][] nutrition, List<Range> ranges, int max_repeat,
                Integer min_gap, List<Count> counts, int[] cost, Budget budget, Taste taste, int[][][] usage,
                int[] stock, int[] package_, Shopping shopping, List<Expiry> expiry) {
    record Slot(int day, boolean fixed, int[] domain, int[] portions) {
    }

    record Range(int nutrient, List<Integer> days, Integer lo, Integer hi, Integer weight, int priority) {
    }

    record Count(int[] slots, int[] recipes, int lo, int hi, int priority) {
    }

    record Budget(int max, Integer weight) {
    }

    record Taste(int[] cost, int weight) {
    }

    record Shopping(int item, @com.google.gson.annotations.SerializedName("package") int pack) {
    }

    record Expiry(int ingredient, int day, int weight) {
    }

    /** Portion q of recipe r is the choice r * portions + q. */
    int recipe(int choice) {
        return choice / portions.length;
    }

    int served(int choice) {
        return portions[choice % portions.length];
    }

    int nutrition(int p, int choice) {
        return (nutrition[p][recipe(choice)] * served(choice) + 5) / 10;
    }
}
