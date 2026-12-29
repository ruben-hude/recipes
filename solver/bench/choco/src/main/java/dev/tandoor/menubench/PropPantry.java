package dev.tandoor.menubench;

import org.chocosolver.solver.constraints.Propagator;
import org.chocosolver.solver.constraints.PropagatorPriority;
import org.chocosolver.solver.exception.ContradictionException;
import org.chocosolver.solver.variables.IntVar;
import org.chocosolver.util.ESat;

import java.util.Arrays;

/**
 * Lower bounds of the shopping and expiry costs from the meals already chosen, exact once all are.
 * Thousands of ingredients times dozens of slots would need as many element constraints otherwise.
 */
final class PropPantry extends Propagator<IntVar> {
    private final Instance instance;
    private final IntVar[] choices;
    private final IntVar shopping;
    private final IntVar expiry;
    private final long[] used;
    private final int[] touched;
    /** Largest use of the i-th expiring ingredient by a slot, 0 after its expiry day. */
    private final long[][] mostUsed;

    PropPantry(Instance instance, IntVar[] choices, IntVar shopping, IntVar expiry) {
        super(concat(choices, shopping, expiry), PropagatorPriority.LINEAR, false);
        this.instance = instance;
        this.choices = choices;
        this.shopping = shopping;
        this.expiry = expiry;
        used = new long[instance.stock().length];
        touched = new int[used.length];
        mostUsed = new long[instance.expiry().size()][choices.length];
        for (int e = 0; e < mostUsed.length; e++) {
            Instance.Expiry item = instance.expiry().get(e);
            for (int s = 0; s < choices.length; s++) {
                if (instance.slots().get(s).day() <= item.day()) {
                    for (int c = choices[s].getLB(); c <= choices[s].getUB(); c = choices[s].nextValue(c)) {
                        mostUsed[e][s] = Math.max(mostUsed[e][s], use(c, item.ingredient()));
                    }
                }
            }
        }
    }

    private static IntVar[] concat(IntVar[] choices, IntVar... others) {
        IntVar[] all = Arrays.copyOf(choices, choices.length + others.length);
        System.arraycopy(others, 0, all, choices.length, others.length);
        return all;
    }

    private long use(int choice, int ingredient) {
        for (int[] entry : instance.usage()[instance.recipe(choice)]) {
            if (entry[0] == ingredient) {
                return (long) entry[1] * instance.served(choice);
            }
        }
        return 0;
    }

    @Override
    public void propagate(int mask) throws ContradictionException {
        long[] costs = costs();
        boolean complete = Arrays.stream(choices).allMatch(IntVar::isInstantiated);
        bound(shopping, costs[0], complete);
        bound(expiry, costs[1], complete);
    }

    private void bound(IntVar var, long value, boolean complete) throws ContradictionException {
        if (value > var.getUB()) {
            fails();
        }
        var.updateLowerBound((int) value, this);
        if (complete) {
            var.updateUpperBound((int) value, this);
        }
    }

    private long[] costs() {
        int count = 0;
        for (IntVar choice : choices) {
            if (choice.isInstantiated()) {
                int c = choice.getValue();
                for (int[] entry : instance.usage()[instance.recipe(c)]) {
                    if (used[entry[0]] == 0) {
                        touched[count++] = entry[0];
                    }
                    used[entry[0]] += (long) entry[1] * instance.served(c);
                }
            }
        }
        long bought = 0;
        for (int i = 0; i < count; i++) {
            int k = touched[i];
            long missing = used[k] - instance.stock()[k];
            if (instance.shopping() != null && missing > 0) {
                long size = instance.package_()[k];
                bought += instance.shopping().item() + instance.shopping().pack() * ((missing + size - 1) / size);
            }
            used[k] = 0;
        }
        long lost = 0;
        for (int e = 0; e < mostUsed.length; e++) {
            Instance.Expiry item = instance.expiry().get(e);
            long left = instance.stock()[item.ingredient()];
            for (int s = 0; s < choices.length && left > 0; s++) {
                if (mostUsed[e][s] > 0) {
                    left -= choices[s].isInstantiated() ? use(choices[s].getValue(), item.ingredient()) : mostUsed[e][s];
                }
            }
            lost += item.weight() * Math.max(0, left);
        }
        return new long[]{bought, lost};
    }

    @Override
    public ESat isEntailed() {
        if (!Arrays.stream(vars).allMatch(IntVar::isInstantiated)) {
            return ESat.UNDEFINED;
        }
        long[] costs = costs();
        return ESat.eval(costs[0] == shopping.getValue() && costs[1] == expiry.getValue());
    }
}
