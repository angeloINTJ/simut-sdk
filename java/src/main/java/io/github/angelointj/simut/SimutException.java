package io.github.angelointj.simut;

import io.github.angelointj.simut.model.CommitResult;
import java.util.List;

/**
 * Base runtime exception for SIMUT SDK errors.
 */
public class SimutException extends RuntimeException {
    private static final long serialVersionUID = 1L;
    private final int statusCode;

    public SimutException(String message) {
        this(0, message, null);
    }

    public SimutException(String message, Throwable cause) {
        this(0, message, cause);
    }

    public SimutException(int statusCode, String message) {
        this(statusCode, message, null);
    }

    public SimutException(int statusCode, String message, Throwable cause) {
        super(message, cause);
        this.statusCode = statusCode;
    }

    public int getStatusCode() {
        return statusCode;
    }

    /** Authentication / login / lockout error. */
    public static final class SimutAuthException extends SimutException {
        private static final long serialVersionUID = 1L;
        private final int errCode;
        private final int lockSec;

        public SimutAuthException(int statusCode, int errCode, int lockSec, String message) {
            super(statusCode, message);
            this.errCode = errCode;
            this.lockSec = lockSec;
        }

        public int getErrCode() {
            return errCode;
        }

        public int getLockSec() {
            return lockSec;
        }
    }

    /** Raised on HTTP 409 when the account must change its temporary password first. */
    public static final class SimutPasswordChangeRequiredException extends SimutException {
        private static final long serialVersionUID = 1L;
        public SimutPasswordChangeRequiredException(String message) {
            super(409, message);
        }
    }

    /**
     * Raised when {@code POST /api/commit_all} returns HTTP 200 with {@code rejected} fields.
     *
     * <p>The rejected fields and the commit result are not carried through Java serialization ({@link CommitResult} is plain
     * data, not {@code Serializable}): after a round trip they read as an empty list and {@code null}. The message names the
     * rejected fields either way.
     */
    public static final class SimutRejectedException extends SimutException {
        private static final long serialVersionUID = 1L;
        private final transient List<String> rejectedFields;
        private final transient CommitResult commitResult;

        public SimutRejectedException(String message, List<String> rejectedFields, CommitResult commitResult) {
            super(200, message);
            this.rejectedFields = List.copyOf(rejectedFields);
            this.commitResult = commitResult;
        }

        /** The fields the device rejected; empty after a round trip through Java serialization. */
        public List<String> getRejectedFields() {
            return rejectedFields != null ? rejectedFields : List.of();
        }

        /** The answer of the commit; {@code null} after a round trip through Java serialization. */
        public CommitResult getCommitResult() {
            return commitResult;
        }
    }

    /** Raised on HTTP 503 when display is in use or device is rebooting. */
    public static final class SimutBusyException extends SimutException {
        private static final long serialVersionUID = 1L;
        private final int retryAfterSec;

        public SimutBusyException(int retryAfterSec, String message) {
            super(503, message);
            this.retryAfterSec = retryAfterSec;
        }

        public int getRetryAfterSec() {
            return retryAfterSec;
        }
    }

    /** Generic HTTP API error (400, 403, 404, 409, 422, 500, etc.). */
    public static final class SimutApiException extends SimutException {
        private static final long serialVersionUID = 1L;
        private final String responseBody;

        public SimutApiException(int statusCode, String message, String responseBody) {
            super(statusCode, message);
            this.responseBody = responseBody;
        }

        public String getResponseBody() {
            return responseBody;
        }
    }
}
