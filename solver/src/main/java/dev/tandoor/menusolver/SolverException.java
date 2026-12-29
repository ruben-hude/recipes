package dev.tandoor.menusolver;

/** Failure reported to the caller with one of the error codes of the contract. */
class SolverException extends RuntimeException {
    final String code;

    SolverException(String code, String message) {
        super(message);
        this.code = code;
    }
}
