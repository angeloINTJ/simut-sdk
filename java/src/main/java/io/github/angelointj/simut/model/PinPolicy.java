package io.github.angelointj.simut.model;

import java.util.Locale;

/**
 * Active panel PIN policy read from {@code GET /api/config}.
 */
public record PinPolicy(int minLen, int maxLen, int keypad, int alphabet) {

    /**
     * Normalizes a PIN before sending to the API: trims whitespace and uppercases
     * letters when alphanumeric mode ({@code alphabet == 1}) is enabled.
     */
    public String normalizePin(String pin) {
        if (pin == null) return "";
        String trimmed = pin.trim();
        return alphabet == 1 ? trimmed.toUpperCase(Locale.ROOT) : trimmed;
    }

    /** Validates a PIN against length and alphabet rules. */
    public boolean isValidPin(String pin) {
        if (pin == null) return false;
        if (pin.length() < minLen || pin.length() > maxLen) return false;
        for (int i = 0; i < pin.length(); i++) {
            char c = pin.charAt(i);
            if (c >= '0' && c <= '9') continue;
            if (alphabet == 1 && c >= 'A' && c <= 'Z') continue;
            return false;
        }
        return true;
    }
}
