package io.github.angelointj.simut.model;

/**
 * Min/max alarm limit pair for a single channel. {@code null} keeps the existing bound: it goes out as
 * {@code "temp":[null,30.0]}, which the firmware reads as "keep the minimum, set the maximum" ({@code jsonLimitPair}
 * in WebJsonSlice.h takes {@code null} or an empty element as "keep this bound", in {@code alarms.sensors}).
 *
 * @param min lower limit; {@code null} is sent as JSON null and the firmware keeps its current minimum
 * @param max upper limit; {@code null} is sent as JSON null and the firmware keeps its current maximum
 */
public record ChannelLimit(Double min, Double max) {
    /**
     * Creates a limit pair with both sides set.
     *
     * @param min lower limit
     * @param max upper limit
     * @return the pair ({@code min}, {@code max})
     */
    public static ChannelLimit of(double min, double max) {
        return new ChannelLimit(min, max);
    }
}
