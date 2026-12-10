package io.github.angelointj.simut.model;

import java.util.Locale;

/**
 * Active panel PIN policy read from {@code GET /api/config}.
 *
 * @param minLen the minimum PIN length in characters, 4 when the device omits it
 * @param maxLen the maximum PIN length in characters, 8 when the device omits it
 * @param keypad the glyphs per key ({@code pin_kb}), 1, 2 or 3, which caps the PIN at 16, 12 or 8 characters;
 *     3 when the device omits it
 * @param alphabet the allowed characters, 0 for digits only and 1 for upper-case alphanumeric;
 *     0 when the device omits it
 */
public record PinPolicy(int minLen, int maxLen, int keypad, int alphabet) {

    /**
     * Normalizes a PIN before sending to the API: trims whitespace and uppercases
     * letters when alphanumeric mode ({@code alphabet == 1}) is enabled.
     *
     * @param pin the PIN to normalize, may be {@code null}
     * @return the normalized PIN, or an empty string when {@code pin} is {@code null}
     */
    public String normalizePin(String pin) {
        if (pin == null) return "";
        String trimmed = pin.trim();
        return alphabet == 1 ? trimmed.toUpperCase(Locale.ROOT) : trimmed;
    }

    /**
     * Validates a PIN against length and alphabet rules.
     *
     * @param pin the PIN to check, may be {@code null}
     * @return {@code true} when the PIN is not {@code null}, its length is within {@code minLen} and
     *     {@code maxLen}, and every character is a digit or, in alphanumeric mode, an upper-case letter
     */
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
