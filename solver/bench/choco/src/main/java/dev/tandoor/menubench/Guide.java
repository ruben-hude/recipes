package dev.tandoor.menubench;

import org.chocosolver.solver.search.strategy.selectors.values.IntValueSelector;
import org.chocosolver.solver.variables.IntVar;

import java.util.HashMap;
import java.util.Map;
import java.util.Random;

/** Randomised greedy choice: the best of a few random values, judged on the objective the menu is heading to. */
final class Guide implements IntValueSelector {
    private final Instance instance;
    private final IntVar[] choices;
    private final Map<IntVar, Integer> slotOf = new HashMap<>();
    private final Random random;
    private final int draws;

    Guide(Instance instance, IntVar[] choices, long seed, int draws) {
        this.instance = instance;
        this.choices = choices;
        this.draws = draws;
        random = new Random(seed);
        for (int s = 0; s < choices.length; s++) {
            slotOf.put(choices[s], s);
        }
    }

    @Override
    public int selectValue(IntVar var) {
        int slot = slotOf.get(var);
        int[] values = var.stream().toArray();
        int ranges = instance.ranges().size();
        double[] done = new double[ranges];
        double[] progress = new double[ranges];
        int day = instance.slots().get(slot).day();
        for (int i = 0; i < ranges; i++) {
            Instance.Range range = instance.ranges().get(i);
            if (range.days().contains(day)) {
                int size = 0;
                int known = 1;
                for (int s = 0; s < choices.length; s++) {
                    if (range.days().contains(instance.slots().get(s).day())) {
                        size++;
                        if (choices[s].isInstantiated()) {
                            known++;
                            done[i] += instance.nutrition(range.nutrient(), choices[s].getValue());
                        }
                    }
                }
                progress[i] = (double) known / size;
            }
        }
        double spent = 0;
        int known = 1;
        Map<Integer, Long> used = new HashMap<>();
        for (IntVar choice : choices) {
            if (choice.isInstantiated()) {
                int c = choice.getValue();
                known++;
                spent += (double) instance.cost()[instance.recipe(c)] * instance.served(c);
                for (int[] entry : instance.usage()[instance.recipe(c)]) {
                    used.merge(entry[0], (long) entry[1] * instance.served(c), Long::sum);
                }
            }
        }
        int best = values[0];
        double bestScore = Double.POSITIVE_INFINITY;
        for (int i = 0; i < draws; i++) {
            int c = values[random.nextInt(values.length)];
            double score = score(c, day, done, progress, spent, (double) known / choices.length, used);
            if (score < bestScore) {
                bestScore = score;
                best = c;
            }
        }
        return best;
    }

    private double score(int c, int day, double[] done, double[] progress, double spent, double part,
                         Map<Integer, Long> used) {
        int recipe = instance.recipe(c);
        double score = 0;
        for (int i = 0; i < done.length; i++) {
            if (progress[i] > 0) {
                Instance.Range range = instance.ranges().get(i);
                double total = (done[i] + instance.nutrition(range.nutrient(), c)) / progress[i];
                double gap = (range.lo() == null ? 0 : Math.max(0, range.lo() - total))
                        + (range.hi() == null ? 0 : Math.max(0, total - range.hi()));
                double weight = range.weight() != null ? range.weight()
                        : 1e6 / Math.max(1, range.hi() == null ? range.lo() : range.hi());
                score += weight * gap * progress[i];
            }
        }
        if (instance.budget() != null) {
            double total = (spent + (double) instance.cost()[recipe] * instance.served(c)) / part;
            double weight = instance.budget().weight() != null ? instance.budget().weight()
                    : 1e6 / Math.max(1, instance.budget().max());
            score += weight * Math.max(0, total - instance.budget().max()) * part;
        }
        if (instance.taste() != null) {
            score += (double) instance.taste().weight() * instance.taste().cost()[recipe];
        }
        for (int[] entry : instance.usage()[recipe]) {
            long before = used.getOrDefault(entry[0], 0L);
            long after = before + (long) entry[1] * instance.served(c);
            if (instance.shopping() != null) {
                score += bought(entry[0], after) - bought(entry[0], before);
            }
            for (Instance.Expiry expiry : instance.expiry()) {
                if (expiry.ingredient() == entry[0] && day <= expiry.day()) {
                    score -= (double) expiry.weight() * Math.min(after - before,
                            Math.max(0, instance.stock()[entry[0]] - before));
                }
            }
        }
        return score;
    }

    private double bought(int k, long used) {
        long missing = used - instance.stock()[k];
        long size = instance.package_()[k];
        return missing <= 0 ? 0 : instance.shopping().item() + (double) instance.shopping().pack() * ((missing + size - 1) / size);
    }
}
