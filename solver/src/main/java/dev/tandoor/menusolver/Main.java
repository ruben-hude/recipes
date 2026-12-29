package dev.tandoor.menusolver;

import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonParseException;

import java.io.IOException;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.io.Reader;
import java.nio.charset.StandardCharsets;

/** Reads an instance on stdin and writes the solution on stdout. Failures are reported with the ERROR status. */
public final class Main {
    static final String SCHEMA_VERSION = "2.0";
    static final Gson GSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
            .disableHtmlEscaping()
            .create();

    private Main() {
    }

    public static void main(String[] args) throws IOException {
        long start = System.nanoTime();
        PrintStream out = System.out;
        // Choco logs on stdout, which must only contain the solution
        System.setOut(System.err);
        String answer;
        try (Reader in = new InputStreamReader(System.in, StandardCharsets.UTF_8)) {
            answer = run(in, start);
        }
        out.write(answer.getBytes(StandardCharsets.UTF_8));
        out.flush();
    }

    static String run(Reader in, long start) {
        Instance instance = null;
        try {
            instance = GSON.fromJson(in, Instance.class);
            if (instance == null) {
                throw new SolverException("INVALID_INPUT", "empty input");
            }
            if (!SCHEMA_VERSION.equals(instance.schemaVersion())) {
                throw new SolverException("UNSUPPORTED_VERSION", "unsupported version " + instance.schemaVersion());
            }
            return GSON.toJson(new MenuSolver(instance, start).solve());
        } catch (SolverException e) {
            return failure(instance, start, e.code, e.getMessage());
        } catch (JsonParseException e) {
            return failure(instance, start, "INVALID_INPUT", String.valueOf(e.getMessage()));
        } catch (OutOfMemoryError e) {
            return failure(instance, start, "OUT_OF_MEMORY", "not enough memory");
        } catch (RuntimeException | StackOverflowError e) {
            e.printStackTrace();
            return failure(instance, start, "INTERNAL", e.toString());
        }
    }

    private static String failure(Instance instance, long start, String code, String message) {
        String requestId = instance == null || instance.requestId() == null ? "unknown" : instance.requestId();
        long seed = instance == null || instance.limits() == null ? 0 : instance.limits().seed();
        return GSON.toJson(new Solution(SCHEMA_VERSION, requestId, Solution.Status.ERROR, null, null, null, null,
                new Solution.Failure(code, message), MenuSolver.stats(start, 0, seed)));
    }
}
