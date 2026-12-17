package io.github.angelointj.simut;

import io.github.angelointj.simut.model.CommitResult;
import java.util.List;

/**
 * Base runtime exception for SIMUT SDK errors.
 */
public class SimutException extends RuntimeException {
    private static final long serialVersionUID = 1L;
    /** The HTTP status code of the device's answer, or 0 when the error has none. */
    private final int statusCode;

    /**
     * Creates an exception with a message, no HTTP status code and no cause.
     *
     * @param message the detail message
     */
    public SimutException(String message) {
        this(0, message, null);
    }

    /**
     * Creates an exception with a message and a cause, and no HTTP status code.
     *
     * @param message the detail message
     * @param cause the cause, or {@code null} if there is none
     */
    public SimutException(String message, Throwable cause) {
        this(0, message, cause);
    }

    /**
     * Creates an exception with an HTTP status code and a message, and no cause.
     *
     * @param statusCode the HTTP status code of the device's answer
     * @param message the detail message
     */
    public SimutException(int statusCode, String message) {
        this(statusCode, message, null);
    }

    /**
     * Creates an exception with an HTTP status code, a message and a cause.
     *
     * @param statusCode the HTTP status code of the device's answer
     * @param message the detail message
     * @param cause the cause, or {@code null} if there is none
     */
    public SimutException(int statusCode, String message, Throwable cause) {
        super(message, cause);
        this.statusCode = statusCode;
    }

    /**
     * Returns the HTTP status code of the device's answer.
     *
     * @return the status code, or 0 when the error has none
     */
    public int getStatusCode() {
        return statusCode;
    }

    /** Authentication / login / lockout error. */
    public static final class SimutAuthException extends SimutException {
        private static final long serialVersionUID = 1L;
        /** The {@code err} field of the firmware's answer, or 0 when the answer has none. */
        private final int errCode;
        /** The seconds of lockout, or 0 when there is none. */
        private final int lockSec;

        /**
         * Creates an exception for a failed login or a locked-out client IP.
         *
         * @param statusCode the HTTP status code of the device's answer
         * @param errCode the {@code err} field of the firmware's answer, or 0 if it has none
         * @param lockSec the seconds of lockout, or 0 if there is none
         * @param message the detail message
         */
        public SimutAuthException(int statusCode, int errCode, int lockSec, String message) {
            super(statusCode, message);
            this.errCode = errCode;
            this.lockSec = lockSec;
        }

        /**
         * Returns the error code that the firmware gave for the failed login.
         *
         * @return the {@code err} field of the firmware's answer, or 0 if it has none
         */
        public int getErrCode() {
            return errCode;
        }

        /**
         * Returns the seconds of lockout.
         *
         * @return the seconds of lockout, or 0 if there is none
         */
        public int getLockSec() {
            return lockSec;
        }
    }

    /** Raised on HTTP 409 when the account must change its temporary password first. */
    public static final class SimutPasswordChangeRequiredException extends SimutException {
        private static final long serialVersionUID = 1L;
        /**
         * Creates an exception for an account that must first change its password via {@code /api/force_chpass}.
         *
         * @param message the detail message
         */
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

        /**
         * Creates an exception for an answer with HTTP 200 in which the device refused some fields.
         *
         * @param message the detail message
         * @param rejectedFields the fields the device rejected, which the exception copies
         * @param commitResult the answer of the commit
         * @throws NullPointerException if {@code rejectedFields} is {@code null} or has a {@code null} element
         */
        public SimutRejectedException(String message, List<String> rejectedFields, CommitResult commitResult) {
            super(200, message);
            this.rejectedFields = List.copyOf(rejectedFields);
            this.commitResult = commitResult;
        }

        /**
         * The fields the device rejected; empty after a round trip through Java serialization.
         *
         * @return the rejected fields, never {@code null}
         */
        public List<String> getRejectedFields() {
            return rejectedFields != null ? rejectedFields : List.of();
        }

        /**
         * The answer of the commit; {@code null} after a round trip through Java serialization.
         *
         * @return the commit result, or {@code null} for a deserialized copy
         */
        public CommitResult getCommitResult() {
            return commitResult;
        }
    }

    /**
     * Raised on HTTP 503 with {@code Retry-After} (display in use) after busy retries are exhausted.
     * During a reboot the device is unreachable and calls fail with {@link SimutException}.
     */
    public static final class SimutBusyException extends SimutException {
        private static final long serialVersionUID = 1L;
        /** The seconds to wait before trying again, from the {@code Retry-After} header or an SDK default. */
        private final int retryAfterSec;

        /**
         * Creates an exception for a device that answered 503 because it is busy.
         *
         * @param retryAfterSec the seconds to wait before trying again
         * @param message the detail message
         */
        public SimutBusyException(int retryAfterSec, String message) {
            super(503, message);
            this.retryAfterSec = retryAfterSec;
        }

        /**
         * Returns how long the device asks the caller to wait.
         *
         * @return the seconds to wait, from the {@code Retry-After} header or an SDK default when it is missing
         */
        public int getRetryAfterSec() {
            return retryAfterSec;
        }
    }

    /** Generic HTTP API error (400, 403, 404, 409, 422, 500, etc.). */
    public static final class SimutApiException extends SimutException {
        private static final long serialVersionUID = 1L;
        /** The whole body of the device's answer; the message keeps at most 200 cleaned characters of it. */
        private final String responseBody;

        /**
         * Creates an exception for an HTTP error answer of the device.
         *
         * @param statusCode the HTTP status code of the answer
         * @param message the detail message
         * @param responseBody the whole body of the answer
         */
        public SimutApiException(int statusCode, String message, String responseBody) {
            super(statusCode, message);
            this.responseBody = responseBody;
        }

        /**
         * Returns the body of the device's error answer.
         *
         * @return the whole answer, of which the message keeps at most 200 cleaned characters
         */
        public String getResponseBody() {
            return responseBody;
        }
    }
}
