package dev.tandoor.menubench;

import com.google.gson.FieldNamingStrategy;
import com.google.gson.GsonBuilder;
import org.chocosolver.solver.Model;
import org.chocosolver.solver.Solver;
import org.chocosolver.solver.constraints.Constraint;
import org.chocosolver.solver.exception.ContradictionException;
import org.chocosolver.solver.search.SearchState;
import org.chocosolver.solver.search.limits.FailCounter;
import org.chocosolver.solver.search.loop.lns.neighbors.IntNeighbor;
import org.chocosolver.solver.search.strategy.Search;
import org.chocosolver.solver.search.strategy.selectors.values.IntDomainRandom;
import org.chocosolver.solver.search.strategy.selectors.values.IntValueSelector;
import org.chocosolver.solver.search.strategy.selectors.variables.FirstFail;
import org.chocosolver.solver.variables.BoolVar;
import org.chocosolver.solver.variables.IntVar;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;
import java.util.stream.IntStream;

/**
 * Full menu model in Choco. Usage: instance.json [--time s] [--seed n] [--search random|guided|lns] [--explain 1].
 * Prints one JSON line per improving menu, {"t", "menu"}, then the final result.
 */
final class FullMenu {
    private final Instance in;
    private final Model model = new Model("full-menu");
    private final IntVar[] choices;
    private final IntVar[] recipes;
    private final Map<Integer, int[]> tables = new HashMap<>();
    private final Map<List<Integer>, IntVar> eaten = new HashMap<>();
    /** Terms of the objective: cost to minimise, or priority of the constraints kept when explaining. */
    private final List<IntVar> terms = new ArrayList<>();
    private final List<Integer> weights = new ArrayList<>();
    private final boolean explain;

    private FullMenu(Instance in, boolean explain) {
        this.in = in;
        this.explain = explain;
        int q = in.portions().length;
        int[] recipeOf = IntStream.range(0, in.cost().length * q).map(in::recipe).toArray();
        choices = new IntVar[in.slots().size()];
        recipes = new IntVar[choices.length];
        for (int s = 0; s < choices.length; s++) {
            Instance.Slot slot = in.slots().get(s);
            choices[s] = model.intVar("c" + s, Arrays.stream(slot.domain())
                    .flatMap(r -> Arrays.stream(slot.portions()).map(p -> r * q + p)).toArray());
            if (q == 1) {
                recipes[s] = choices[s];
            } else {
                recipes[s] = model.intVar("x" + s, slot.domain());
                model.element(recipes[s], recipeOf, choices[s]).post();
            }
        }
        nutrition();
        variety();
        costs();
    }

    /** Posts a hard constraint, or makes it optional when explaining. */
    private void hard(Constraint constraint, BoolVar kept) {
        if (explain) {
            constraint.impliedBy(kept);
        } else {
            constraint.post();
        }
    }

    private BoolVar kept(int priority) {
        if (!explain) {
            return null;
        }
        BoolVar kept = model.boolVar();
        term(kept, priority);
        return kept;
    }

    private void term(IntVar var, int weight) {
        terms.add(var);
        weights.add(weight);
    }

    private IntVar tableOf(int[] table, IntVar choice) {
        int min = Integer.MAX_VALUE;
        int max = Integer.MIN_VALUE;
        for (int c = choice.getLB(); c != Integer.MAX_VALUE; c = choice.nextValue(c)) {
            min = Math.min(min, table[c]);
            max = Math.max(max, table[c]);
        }
        if (min == max) {
            return model.intVar(min);
        }
        IntVar value = model.intVar(model.generateName("v"), min, max, true);
        model.element(value, table, choice).post();
        return value;
    }

    private IntVar sum(List<IntVar> vars) {
        long max = vars.stream().mapToLong(IntVar::getUB).sum();
        if (max > IntVar.MAX_INT_BOUND * 100L) {
            throw new ArithmeticException("sum out of the 32-bit range: " + max);
        }
        IntVar total = model.intVar(model.generateName("t"), vars.stream().mapToInt(IntVar::getLB).sum(), (int) max, true);
        model.sum(vars.toArray(IntVar[]::new), "=", total).post();
        return total;
    }

    private IntVar excess(int sign, IntVar total, int bound) {
        int max = sign > 0 ? total.getUB() - bound : bound - total.getLB();
        if (max <= 0) {
            return model.intVar(0);
        }
        IntVar excess = model.intVar(model.generateName("e"), 0, max, true);
        model.max(excess, new IntVar[]{model.intView(sign, total, -sign * bound), model.intVar(0)}).post();
        return excess;
    }

    // ---- nutrition ----

    private IntVar total(int p, List<Integer> days) {
        IntVar known = eaten.get(key(p, days));
        if (known != null) {
            return known;
        }
        List<IntVar> parts = new ArrayList<>();
        if (days.size() > 1) {
            days.forEach(d -> parts.add(total(p, List.of(d))));
        } else {
            int[] table = tables.computeIfAbsent(p, k ->
                    IntStream.range(0, in.cost().length * in.portions().length).map(c -> in.nutrition(p, c)).toArray());
            for (int s = 0; s < choices.length; s++) {
                if (in.slots().get(s).day() == days.get(0)) {
                    parts.add(tableOf(table, choices[s]));
                }
            }
        }
        IntVar total = parts.isEmpty() ? model.intVar(0) : sum(parts);
        eaten.put(key(p, days), total);
        return total;
    }

    private static List<Integer> key(int p, List<Integer> days) {
        List<Integer> key = new ArrayList<>(days);
        key.add(0, p);
        return key;
    }

    private void nutrition() {
        for (Instance.Range range : in.ranges()) {
            if (explain && range.weight() != null) {
                continue;
            }
            IntVar total = total(range.nutrient(), range.days());
            if (range.weight() == null) {
                BoolVar kept = kept(range.priority());
                if (range.lo() != null) {
                    hard(model.arithm(total, ">=", range.lo()), kept);
                }
                if (range.hi() != null) {
                    hard(model.arithm(total, "<=", range.hi()), kept);
                }
            } else {
                if (range.lo() != null) {
                    term(excess(-1, total, range.lo()), range.weight());
                }
                if (range.hi() != null) {
                    term(excess(1, total, range.hi()), range.weight());
                }
            }
        }
    }

    // ---- variety ----

    private void allDifferent(IntVar[] vars, BoolVar kept) {
        if (vars.length < 2) {
            return;
        }
        if (explain) {
            IntVar distinct = model.intVar(model.generateName("d"), 1, vars.length);
            model.nValues(vars, distinct).post();
            hard(model.arithm(distinct, "=", vars.length), kept);
        } else {
            model.allDifferent(vars).post();
        }
    }

    private void variety() {
        BoolVar kept = kept(5);
        if (in.max_repeat() == 1) {
            allDifferent(recipes, kept);
        } else {
            Map<Integer, Integer> domains = new TreeMap<>();
            in.slots().forEach(s -> Arrays.stream(s.domain()).forEach(r -> domains.merge(r, 1, Integer::sum)));
            int[] values = domains.entrySet().stream().filter(e -> e.getValue() > in.max_repeat())
                    .mapToInt(Map.Entry::getKey).toArray();
            if (values.length > 0) {
                IntVar[] occurrences = model.intVarArray("o", values.length, 0, explain ? recipes.length : in.max_repeat());
                model.globalCardinality(recipes, values, occurrences, false).post();
                if (explain) {
                    IntVar most = model.intVar("most", 0, recipes.length);
                    model.max(most, occurrences).post();
                    hard(model.arithm(most, "<=", in.max_repeat()), kept);
                }
            }
        }
        if (in.min_gap() != null) {
            BoolVar keptGap = kept(2);
            for (int a = 0; a <= Math.max(0, in.horizon() - in.min_gap()); a++) {
                int first = a;
                allDifferent(IntStream.range(0, recipes.length).filter(s -> {
                    int day = in.slots().get(s).day();
                    return first <= day && day < first + in.min_gap();
                }).mapToObj(s -> recipes[s]).toArray(IntVar[]::new), keptGap);
            }
        }
        for (Instance.Count count : in.counts()) {
            IntVar[] vars = Arrays.stream(count.slots()).mapToObj(s -> recipes[s]).toArray(IntVar[]::new);
            IntVar found = model.intVar(model.generateName("n"), 0, vars.length);
            model.among(found, vars, count.recipes()).post();
            BoolVar keptCount = kept(count.priority());
            hard(model.arithm(found, ">=", count.lo()), keptCount);
            hard(model.arithm(found, "<=", count.hi()), keptCount);
        }
    }

    // ---- budget, taste, pantry ----

    private void costs() {
        int size = in.cost().length * in.portions().length;
        if (in.budget() != null && !(explain && in.budget().weight() != null)) {
            int[] table = IntStream.range(0, size).map(c -> in.cost()[in.recipe(c)] * in.served(c)).toArray();
            IntVar spent = sum(Arrays.stream(choices).map(c -> tableOf(table, c)).toList());
            if (in.budget().weight() == null) {
                hard(model.arithm(spent, "<=", in.budget().max()), kept(4));
            } else {
                term(excess(1, spent, in.budget().max()), in.budget().weight());
            }
        }
        if (explain) {
            return;
        }
        if (in.taste() != null) {
            int[] table = IntStream.range(0, size).map(c -> in.taste().cost()[in.recipe(c)]).toArray();
            IntStream.range(0, choices.length).filter(s -> !in.slots().get(s).fixed())
                    .forEach(s -> term(tableOf(table, choices[s]), in.taste().weight()));
        }
        if (in.shopping() != null || !in.expiry().isEmpty()) {
            IntVar shopping = model.intVar("shopping", 0, 100_000_000, true);
            IntVar expiry = model.intVar("expiry", 0, 100_000_000, true);
            new Constraint("pantry", new PropPantry(in, choices, shopping, expiry)).post();
            term(shopping, 1);
            term(expiry, 1);
        }
    }

    private IntVar objective() {
        long max = 0;
        for (int i = 0; i < terms.size(); i++) {
            max += (long) weights.get(i) * terms.get(i).getUB();
        }
        IntVar objective = model.intVar("Z", 0, (int) Math.min(max, 2_000_000_000L), true);
        model.scalar(terms.toArray(IntVar[]::new), weights.stream().mapToInt(Integer::intValue).toArray(), "=",
                objective).post();
        return objective;
    }

    // ---- search ----

    /** Frees a few slots, often on the same day, and keeps the others. */
    private static final class FewSlots extends IntNeighbor {
        private final Instance in;
        private final Random random;

        FewSlots(Instance in, IntVar[] choices, long seed) {
            super(choices);
            this.in = in;
            random = new Random(seed);
        }

        @Override
        public void fixSomeVariables() throws ContradictionException {
            int size = 2 + random.nextInt(4);
            int day = random.nextInt(in.horizon());
            boolean sameDay = random.nextBoolean();
            boolean[] free = new boolean[variables.length];
            for (int i = 0; i < size; i++) {
                int s = random.nextInt(free.length);
                free[s] = !sameDay || in.slots().get(s).day() == day || i < 2;
            }
            if (sameDay) {
                for (int s = 0; s < free.length; s++) {
                    free[s] |= in.slots().get(s).day() == day && random.nextInt(4) > 0;
                }
            }
            for (int s = 0; s < free.length; s++) {
                if (!free[s] && variables[s].contains(values[s])) {
                    freeze(s);
                }
            }
        }

        @Override
        public void restrictLess() {
            // the size is drawn again for every fragment
        }
    }

    private static final class Clock {
        private final long start = java.lang.management.ManagementFactory.getRuntimeMXBean().getStartTime();

        double seconds() {
            return (System.currentTimeMillis() - start) / 1000.0;
        }
    }

    private void solve(Clock clock, double timeLimit, long seed, String search, int draws) {
        IntVar objective = objective();
        model.setObjective(explain ? Model.MAXIMIZE : Model.MINIMIZE, objective);
        Solver solver = model.getSolver();
        IntValueSelector values = search.equals("random") || explain
                ? new IntDomainRandom(seed) : new Guide(in, choices, seed, draws);
        List<BoolVar> kept = terms.stream().filter(BoolVar.class::isInstance).map(BoolVar.class::cast).toList();
        solver.setSearch(explain
                ? new org.chocosolver.solver.search.strategy.strategy.AbstractStrategy<?>[]{
                        Search.inputOrderUBSearch(kept.toArray(BoolVar[]::new)),
                        Search.intVarSearch(new FirstFail(model), values, choices)}
                : new org.chocosolver.solver.search.strategy.strategy.AbstractStrategy<?>[]{
                        Search.intVarSearch(new FirstFail(model), values, choices)});
        solver.limitTime((long) Math.max(1, 1000 * (timeLimit - clock.seconds())));
        double built = clock.seconds();
        if (search.equals("lns")) {
            solver.setLNS(new FewSlots(in, choices, seed), new FailCounter(model, 30));
        }
        long claimed = -1;
        while (solver.solve()) {
            claimed = objective.getValue();
            System.out.printf(java.util.Locale.ROOT, "{\"t\": %.3f, \"menu\": %s}%n", clock.seconds(), menu());
            System.out.flush();
        }
        // LNS only explores fragments: it cannot prove anything
        boolean complete = !search.equals("lns") && solver.getSearchState() == SearchState.TERMINATED;
        String status = claimed < 0 ? complete ? "INFEASIBLE" : "UNKNOWN" : complete ? "OPTIMAL" : "FEASIBLE";
        System.out.printf(java.util.Locale.ROOT, "{\"solver\": \"choco\", \"status\": \"%s\", \"build_s\": %.3f, "
                        + "\"claimed\": %d, \"nodes\": %d, \"wall_s\": %.3f}%n", status, built, claimed,
                solver.getNodeCount(), clock.seconds());
    }

    private String menu() {
        int q = in.portions().length;
        return Arrays.toString(Arrays.stream(choices).map(c -> "[" + c.getValue() / q + ", " + c.getValue() % q + "]").toArray());
    }

    public static void main(String[] args) throws IOException {
        Clock clock = new Clock();
        Map<String, String> options = new HashMap<>();
        for (int i = 1; i < args.length; i += 2) {
            options.put(args[i], args[i + 1]);
        }
        FieldNamingStrategy names = field -> field.getName().equals("package_") ? "package" : field.getName();
        Instance instance = new GsonBuilder().setFieldNamingStrategy(names).create()
                .fromJson(Files.readString(Path.of(args[0])), Instance.class);
        new FullMenu(instance, options.getOrDefault("--explain", "0").equals("1"))
                .solve(clock, Double.parseDouble(options.getOrDefault("--time", "10")),
                        Long.parseLong(options.getOrDefault("--seed", "0")), options.getOrDefault("--search", "lns"),
                        Integer.parseInt(options.getOrDefault("--draws", "40")));
    }
}
