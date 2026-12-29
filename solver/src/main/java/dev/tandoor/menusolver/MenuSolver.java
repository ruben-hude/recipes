package dev.tandoor.menusolver;

import java.io.IOException;
import java.io.InputStream;
import java.util.Properties;

/** Entry point of the constraint model of docs/modele_solveur.typ. The model is not implemented yet. */
final class MenuSolver {
    private static final String CHOCO_VERSION = chocoVersion();

    private final Instance instance;
    private final long start;

    /** @param start System.nanoTime() at launch: the time limit covers parsing and model building */
    MenuSolver(Instance instance, long start) {
        this.instance = instance;
        this.start = start;
    }

    Solution solve() {
        throw new SolverException("INTERNAL", "the menu model is not implemented yet");
    }

    static Solution.Stats stats(long start, long found, long seed) {
        return new Solution.Stats("choco", CHOCO_VERSION, elapsedMs(start), found, 1, seed);
    }

    private static long elapsedMs(long start) {
        return (System.nanoTime() - start) / 1_000_000;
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
