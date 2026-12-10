package io.github.angelointj.simut.model;

/**
 * Result of creating a user. {@code temporaryPassword} is returned once by the device.
 * If {@code pinRejected} is {@code true}, the account was created WITHOUT a panel PIN.
 *
 * <p>{@link #toString()} masks the temporary password so it never ends up in logs by accident.
 *
 * @param username name of the account that was created
 * @param temporaryPassword one-time temporary password of the account, to hand to the user once
 * @param pinRejected {@code true} if the device refused the panel PIN, so the account has no PIN
 */
public record CreatedUser(String username, String temporaryPassword, boolean pinRejected) {
    @Override
    public String toString() {
        return "CreatedUser[username=" + username + ", temporaryPassword=***, pinRejected=" + pinRejected + "]";
    }
}
