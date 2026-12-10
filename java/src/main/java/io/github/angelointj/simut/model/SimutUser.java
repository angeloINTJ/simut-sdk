package io.github.angelointj.simut.model;

/**
 * User account entry returned by {@code GET /api/users}.
 * {@code hasPin} is {@code null} on headless firmware variants (alpha/air).
 *
 * @param id the user identifier
 * @param name the user name, empty when absent
 * @param perms the permissions value reported by the firmware
 * @param hasPin whether the user has a PIN, or {@code null} when the firmware omits {@code pin}
 *     (a device without a panel)
 */
public record SimutUser(int id, String name, int perms, Boolean hasPin) {
}
