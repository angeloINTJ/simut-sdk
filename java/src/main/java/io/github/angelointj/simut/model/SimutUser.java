package io.github.angelointj.simut.model;

/**
 * User account entry returned by {@code GET /api/users}.
 * {@code hasPin} is {@code null} on headless firmware variants (alpha/air).
 */
public record SimutUser(int id, String name, int perms, Boolean hasPin) {
}
