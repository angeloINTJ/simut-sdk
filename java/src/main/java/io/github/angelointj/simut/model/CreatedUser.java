package io.github.angelointj.simut.model;

/**
 * Result of creating a user. {@code temporaryPassword} is returned once by the device.
 * If {@code pinRejected} is {@code true}, the account was created WITHOUT a panel PIN.
 *
 * <p>{@link #toString()} masks the temporary password so it never ends up in logs by accident.
 */
public record CreatedUser(String username, String temporaryPassword, boolean pinRejected) {
    @Override
    public String toString() {
        return "CreatedUser[username=" + username + ", temporaryPassword=***, pinRejected=" + pinRejected + "]";
    }
}
