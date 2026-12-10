package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Response returned by {@code POST /api/commit_all}.
 *
 * @param status {@code "ok"} for a commit, or {@code "dry"} for a dry run that wrote nothing
 * @param reboot whether the device will restart (in a dry run, whether a real commit would)
 * @param applied sections the device applied
 * @param rebootFor sections that make the device restart, such as {@code "slots"} or {@code "web"}
 * @param rejected fields the device refused, reported inside an HTTP 200
 * @param creds credentials issued for the accounts the commit created or reset, as {@link IssuedCredential}
 */
public record CommitResult(
    String status,
    boolean reboot,
    List<String> applied,
    List<String> rebootFor,
    List<String> rejected,
    List<IssuedCredential> creds
) {
    /**
     * One-time credential issued by the device; {@link #toString()} masks the password to keep it out of logs.
     *
     * @param username account the commit created or reset
     * @param password one-time temporary password of that account, returned only in this response
     */
    public record IssuedCredential(String username, String password) {
        @Override
        public String toString() {
            return "IssuedCredential[username=" + username + ", password=***]";
        }
    }
}
