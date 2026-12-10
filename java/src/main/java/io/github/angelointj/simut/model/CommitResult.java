package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Response returned by {@code POST /api/commit_all}.
 */
public record CommitResult(
    String status,
    boolean reboot,
    List<String> applied,
    List<String> rebootFor,
    List<String> rejected,
    List<IssuedCredential> creds
) {
    /** One-time credential issued by the device; {@link #toString()} masks the password to keep it out of logs. */
    public record IssuedCredential(String username, String password) {
        @Override
        public String toString() {
            return "IssuedCredential[username=" + username + ", password=***]";
        }
    }
}
