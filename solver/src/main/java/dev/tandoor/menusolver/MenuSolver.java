package dev.tandoor.menusolver;

import dev.tandoor.menusolver.Instance.ConstraintSpec;
import dev.tandoor.menusolver.Instance.Range;
import dev.tandoor.menusolver.Instance.Slot;
import dev.tandoor.menusolver.Solution.Status;
import org.chocosolver.solver.Model;
import org.chocosolver.solver.Solver;
import org.chocosolver.solver.search.SearchState;
import org.chocosolver.solver.search.strategy.Search;
import org.chocosolver.solver.search.strategy.selectors.values.IntDomainRandom;
import org.chocosolver.solver.search.strategy.selectors.variables.FirstFail;
import org.chocosolver.solver.variables.IntVar;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.TreeMap;

/** Constraint model of docs/modele_solveur.typ, sections 2 to 5, 6.1 (min_gap) and 6.2 (count). */
final class MenuSolver {
    private static final String CHOCO_VERSION = chocoVersion();

    /** Variables of a soft range. */
    private record SoftRange(Range range, IntVar under, IntVar over) {
    }

    private final Instance instance;
    private final long start;
    /** Largest bound accepted for a variable: Choco computes with 32-bit integers and rejects Integer.MAX_VALUE. */
    private final long maxBound;
    private final Model model = new Model("menu");
    private final Map<String, int[][]> tables = new HashMap<>();
    private final Map<String, IntVar> recipeOf = new HashMap<>();
    private final Map<List<Integer>, IntVar> dayTotals = new HashMap<>();
    private final Map<Integer, IntVar> planTotals = new HashMap<>();
    private final List<SoftRange> softRanges = new ArrayList<>();
    private final IntVar[] recipes;

    /** @param start System.nanoTime() at launch: the time limit covers parsing and model building */
    MenuSolver(Instance instance, long start) {
        this.instance = instance;
        this.start = start;
        this.maxBound = Math.min(instance.limits().maxInt(), Integer.MAX_VALUE - 1);
        instance.tables().forEach(table -> tables.put(table.id(), table.values()));
        List<Slot> slots = instance.slots();
        recipes = new IntVar[slots.size()];
        for (int i = 0; i < recipes.length; i++) {
            Slot slot = slots.get(i);
            // the domain is given by its values, hence enumerated: IntDomainRandom only draws bounds otherwise
            recipes[i] = model.intVar("x_" + slot.id(), slot.candidates());
            recipeOf.put(slot.id(), recipes[i]);
        }
    }

    Solution solve() {
        instance.ranges().forEach(this::postRange);
        instance.constraints().forEach(this::postConstraint);
        IntVar objective = objective();
        model.setObjective(Model.MINIMIZE, objective);

        Solver solver = model.getSolver();
        solver.setSearch(Search.intVarSearch(new FirstFail(model), new IntDomainRandom(instance.limits().seed()),
                recipes));
        solver.limitTime(Math.max(1, instance.limits().timeLimitMs() - elapsedMs(start)));

        int[] best = null;
        long bestValue = 0;
        List<Solution.Deviation> deviations = null;
        long found = 0;
        boolean stopped = false;
        while (!stopped && solver.solve()) {
            found++;
            best = Arrays.stream(recipes).mapToInt(IntVar::getValue).toArray();
            bestValue = objective.getValue();
            deviations = softRanges.stream()
                    .map(s -> new Solution.Deviation(s.range.id(), s.under.getValue(), s.over.getValue()))
                    .toList();
            stopped = bestValue <= instance.objective().stopAt() || bestValue == 0;
        }
        // Solver.isObjectiveOptimal() also holds after an intermediate solution, so it proves nothing here
        boolean complete = !stopped && solver.getSearchState() == SearchState.TERMINATED;

        Solution.Stats stats = stats(start, found, instance.limits().seed());
        if (best == null) {
            return new Solution(Main.SCHEMA_VERSION, instance.requestId(),
                    complete ? Status.INFEASIBLE : Status.UNKNOWN, null, null, null, null, null, stats);
        }
        List<Solution.Assignment> assignments = new ArrayList<>();
        for (int i = 0; i < best.length; i++) {
            assignments.add(new Solution.Assignment(instance.slots().get(i).id(), best[i]));
        }
        boolean optimal = complete || bestValue == 0;
        return new Solution(Main.SCHEMA_VERSION, instance.requestId(), optimal ? Status.OPTIMAL : Status.FEASIBLE,
                assignments, new Solution.Objective(bestValue), deviations, new Solution.Proven(optimal), null, stats);
    }

    // ---- nutrition ----

    private void postRange(Range range) {
        IntVar total = "day".equals(range.scope().kind())
                ? dayTotal(range.scope().day(), range.nutrient())
                : planTotal(range.nutrient());
        if (range.weight() == null) {
            // a bound outside [LB, UB] is either always or never satisfied: clamping keeps it within 32 bits
            if (range.lo() != null) {
                model.arithm(total, ">=", (int) clamp(range.lo(), total.getLB(), total.getUB() + 1L)).post();
            }
            if (range.hi() != null) {
                model.arithm(total, "<=", (int) clamp(range.hi(), total.getLB() - 1L, total.getUB())).post();
            }
            return;
        }
        IntVar under = range.lo() == null ? model.intVar(0) : excess(range.id() + "_under", -1, total, range.lo());
        IntVar over = range.hi() == null ? model.intVar(0) : excess(range.id() + "_over", 1, total, range.hi());
        softRanges.add(new SoftRange(range, under, over));
    }

    /** max(0, sign * (total - bound)) */
    private IntVar excess(String name, int sign, IntVar total, long bound) {
        long max = sign > 0 ? total.getUB() - bound : bound - total.getLB();
        if (max <= 0) {
            return model.intVar(0);
        }
        checkBound(max, name);
        checkBound(Math.abs(bound), name);
        IntVar excess = model.intVar(name, 0, (int) max, true);
        model.max(excess, new IntVar[]{model.intView(sign, total, (int) (-sign * bound)), model.intVar(0)}).post();
        return excess;
    }

    private IntVar dayTotal(int day, int nutrient) {
        return dayTotals.computeIfAbsent(List.of(day, nutrient), key -> {
            List<IntVar> terms = new ArrayList<>();
            for (int i = 0; i < recipes.length; i++) {
                Slot slot = instance.slots().get(i);
                if (slot.day() == day) {
                    terms.add(contribution(recipes[i], slot, nutrient));
                }
            }
            return sum("N_" + day + "_" + nutrient, terms, instance.dayOffsets()[day][nutrient]);
        });
    }

    private IntVar planTotal(int nutrient) {
        return planTotals.computeIfAbsent(nutrient, p -> {
            List<IntVar> terms = new ArrayList<>();
            for (int day = 0; day < instance.horizonDays(); day++) {
                terms.add(dayTotal(day, p));
            }
            return sum("N_" + p, terms, 0);
        });
    }

    private IntVar contribution(IntVar recipe, Slot slot, int nutrient) {
        int[] values = tables.get(slot.table())[nutrient];
        int min = Arrays.stream(slot.candidates()).map(r -> values[r]).min().orElseThrow();
        int max = Arrays.stream(slot.candidates()).map(r -> values[r]).max().orElseThrow();
        if (min == max) {
            return model.intVar(min);
        }
        checkBound(max, slot.id());
        IntVar contribution = model.intVar("n_" + slot.id() + "_" + nutrient, min, max, true);
        model.element(contribution, values, recipe).post();
        return contribution;
    }

    private IntVar sum(String name, List<IntVar> terms, int constant) {
        long min = constant;
        long max = constant;
        for (IntVar term : terms) {
            min += term.getLB();
            max += term.getUB();
        }
        checkBound(max, name);
        if (min == max) {
            return model.intVar((int) min);
        }
        List<IntVar> all = new ArrayList<>(terms);
        all.add(model.intVar(constant));
        IntVar total = model.intVar(name, (int) min, (int) max, true);
        model.sum(all.toArray(IntVar[]::new), "=", total).post();
        return total;
    }

    private IntVar objective() {
        List<IntVar> vars = new ArrayList<>();
        List<Integer> weights = new ArrayList<>();
        long max = 0;
        for (SoftRange soft : softRanges) {
            for (IntVar deviation : List.of(soft.under, soft.over)) {
                if (deviation.getUB() == 0) {
                    continue;
                }
                long weight = soft.range.weight();
                checkBound(weight, soft.range.id());
                // weight and deviation are below 2^31, so the product fits in a long
                max += weight * deviation.getUB();
                checkBound(max, "objective");
                vars.add(deviation);
                weights.add((int) weight);
            }
        }
        if (vars.isEmpty()) {
            return model.intVar(0);
        }
        IntVar objective = model.intVar("Z", 0, (int) max, true);
        model.scalar(vars.toArray(IntVar[]::new), weights.stream().mapToInt(Integer::intValue).toArray(), "=",
                objective).post();
        return objective;
    }

    private void checkBound(long value, String what) {
        if (value > maxBound) {
            throw new SolverException("INT_OVERFLOW", what + ": " + value + " exceeds " + maxBound);
        }
    }

    // ---- variety ----

    private void postConstraint(ConstraintSpec constraint) {
        switch (constraint.kind()) {
            case "max_repeat" -> postMaxRepeat(constraint.max());
            case "min_gap" -> postMinGap(constraint.days());
            case "count" -> postCount(constraint);
            default -> throw new SolverException("INVALID_INPUT", "unknown constraint kind " + constraint.kind());
        }
    }

    private void postMaxRepeat(int max) {
        if (max == 1) {
            postAllDifferent(Arrays.asList(recipes));
            return;
        }
        // recipes present in at most `max` domains cannot break the constraint
        Map<Integer, Integer> domains = new TreeMap<>();
        for (Slot slot : instance.slots()) {
            for (int recipe : slot.candidates()) {
                domains.merge(recipe, 1, Integer::sum);
            }
        }
        int[] values = domains.entrySet().stream().filter(e -> e.getValue() > max).mapToInt(Map.Entry::getKey)
                .toArray();
        if (values.length > 0) {
            IntVar[] occurrences = model.intVarArray("c", values.length, 0, max);
            model.globalCardinality(recipes, values, occurrences, false).post();
        }
    }

    private void postMinGap(int days) {
        for (int first = 0; first <= Math.max(0, instance.horizonDays() - days); first++) {
            List<IntVar> window = new ArrayList<>();
            for (int i = 0; i < recipes.length; i++) {
                int day = instance.slots().get(i).day();
                if (first <= day && day - first < days) {
                    window.add(recipes[i]);
                }
            }
            postAllDifferent(window);
        }
    }

    private void postAllDifferent(List<IntVar> vars) {
        if (vars.size() > 1) {
            model.allDifferent(vars.toArray(IntVar[]::new)).post();
        }
    }

    private void postCount(ConstraintSpec constraint) {
        int size = constraint.slots().size();
        int min = constraint.min() == null ? 0 : constraint.min();
        int max = constraint.max() == null ? size : Math.min(size, constraint.max());
        if (min > max) {
            model.falseConstraint().post();
            return;
        }
        IntVar[] vars = constraint.slots().stream().map(recipeOf::get).toArray(IntVar[]::new);
        model.among(model.intVar("count_" + constraint.id(), min, max), vars, constraint.recipes()).post();
    }

    // ---- helpers ----

    static Solution.Stats stats(long start, long found, long seed) {
        return new Solution.Stats("choco", CHOCO_VERSION, elapsedMs(start), found, 1, seed);
    }

    private static long elapsedMs(long start) {
        return (System.nanoTime() - start) / 1_000_000;
    }

    private static long clamp(long value, long min, long max) {
        return Math.max(min, Math.min(max, value));
    }

    private static String chocoVersion() {
        Properties properties = new Properties();
        try (InputStream in = MenuSolver.class.getResourceAsStream("/menu-solver.properties")) {
            properties.load(in);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        return properties.getProperty("choco.version");
    }
}
