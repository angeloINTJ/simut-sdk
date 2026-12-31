package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Per-sensor hardware, diagnostic, calibration, and channel details from {@code GET /api/status?sensor=<slot>}
 * (firmware {@code v3.2.5-pro} and newer; {@link #totalReadings()} counts successful readings for every sensor
 * family starting in {@code v3.2.6-pro}).
 *
 * @param slot the sensor slot index ({@code 0..15})
 * @param name the friendly sensor name, empty when absent
 * @param hwId the sensor hardware identifier, empty when absent
 * @param type the sensor type name (for example {@code "DS18B20"}, {@code "DHT22"}, {@code "BME280"}, {@code "BMP280"})
 * @param rom the 16 upper-case hex digits of a paired DS18B20 ROM, or empty when unpaired/non-DS18B20
 * @param provisionEpoch the provisioning epoch of the slot ({@code pe})
 * @param ds18Resolution the DS18B20 resolution in bits, or {@code 0} for other sensor types
 * @param i2cAddress the I2C address (for example {@code "0x76"}), or empty for non-I2C sensors
 * @param pins the pin labels and assigned GPIOs for the sensor
 * @param errorState {@code true} when the sensor is currently in error state ({@code err == 1})
 * @param hardwareMismatch {@code true} when the detected probe does not match the paired ROM ({@code mis == 1})
 * @param totalReadings total successful readings recorded for the sensor ({@code tot})
 * @param consecutiveErrors consecutive failed readings ({@code cerr})
 * @param consecutiveSuccess consecutive successful readings ({@code cok})
 * @param bufferCount current number of samples in the moving-average buffer ({@code buf})
 * @param movingAvgWindow maximum size of the moving-average window ({@code win})
 * @param readIntervalMs sensor read interval in milliseconds ({@code int_ms})
 * @param sampleIntervalMs global sampling interval in milliseconds ({@code samp_ms})
 * @param historyIntervalMin history recording interval in minutes ({@code hist_min})
 * @param lastReadAgeMs age of the last reading in milliseconds ({@code age_ms}), or {@code -1} if never read
 * @param alarmsActive {@code true} when alarms are enabled for the slot ({@code al == 1})
 * @param channels per-channel reading, limit, and calibration details ({@code ch})
 * @param calibrationBlocked true if calibration prevents readings, independently of hardware errors (v3.4.0-pro+)
 */
public record SensorDetail(
    int slot,
    String name,
    String hwId,
    String type,
    String rom,
    long provisionEpoch,
    int ds18Resolution,
    String i2cAddress,
    List<PinAssignment> pins,
    boolean errorState,
    boolean hardwareMismatch,
    long totalReadings,
    int consecutiveErrors,
    int consecutiveSuccess,
    int bufferCount,
    int movingAvgWindow,
    long readIntervalMs,
    long sampleIntervalMs,
    int historyIntervalMin,
    long lastReadAgeMs,
    boolean alarmsActive,
    List<ChannelDetail> channels,
    boolean calibrationBlocked
) {
    /** Compatibility constructor for details without the calibration flag. */
    public SensorDetail(int slot, String name, String hwId, String type, String rom, long provisionEpoch,
            int ds18Resolution, String i2cAddress, List<PinAssignment> pins, boolean errorState,
            boolean hardwareMismatch, long totalReadings, int consecutiveErrors, int consecutiveSuccess,
            int bufferCount, int movingAvgWindow, long readIntervalMs, long sampleIntervalMs,
            int historyIntervalMin, long lastReadAgeMs, boolean alarmsActive, List<ChannelDetail> channels) {
        this(slot, name, hwId, type, rom, provisionEpoch, ds18Resolution, i2cAddress, pins, errorState,
            hardwareMismatch, totalReadings, consecutiveErrors, consecutiveSuccess, bufferCount, movingAvgWindow,
            readIntervalMs, sampleIntervalMs, historyIntervalMin, lastReadAgeMs, alarmsActive, channels, false);
    }

    /** Copies list components defensively so the record stays immutable. */
    public SensorDetail {
        pins = pins == null ? List.of() : List.copyOf(pins);
        channels = channels == null ? List.of() : List.copyOf(channels);
    }

    /**
     * One pin assignment reported for a sensor slot.
     *
     * @param label the pin label (for example {@code "1-Wire"}, {@code "Data"}, {@code "SDA"}, {@code "SCL"})
     * @param gpio the assigned GPIO number, or {@code -1} when unused
     */
    public record PinAssignment(String label, int gpio) {
    }

    /**
     * Per-channel live value, raw reading, limits, and calibration curve metadata.
     *
     * @param key the channel key (for example {@code "temp"}, {@code "hum"}, {@code "press"}, {@code "lux"})
     * @param i18nKey the translation key of the channel (for example {@code "ch_temp"})
     * @param unit the display unit (for example {@code "°C"}, {@code "%"}, {@code "hPa"}, {@code "lx"})
     * @param decimals the configured decimal places ({@code dec})
     * @param value the calibrated mean reading, or {@code null} when unavailable or in error
     * @param rawValue the raw reading before calibration, or {@code null} when unavailable
     * @param minLimit the configured minimum alarm limit
     * @param maxLimit the configured maximum alarm limit
     * @param offset the calibration offset applied at the current point
     * @param calibMode the calibration curve mode ({@code "none"}, {@code "off"}, {@code "lin"}, or {@code "cub"})
     * @param points the calibration curve {@code [raw, ref]} points (empty for {@code "none"}/{@code "off"})
     */
    public record ChannelDetail(
        String key,
        String i18nKey,
        String unit,
        int decimals,
        Double value,
        Double rawValue,
        double minLimit,
        double maxLimit,
        double offset,
        String calibMode,
        List<CalibrationPoint> points
    ) {
        /** Copies {@code points} defensively so the record stays immutable. */
        public ChannelDetail {
            points = points == null ? List.of() : List.copyOf(points);
        }
    }

    /**
     * One calibration curve point as {@code [raw, reference]}.
     *
     * @param raw the raw sensor reading
     * @param reference the reference reading at that point
     */
    public record CalibrationPoint(double raw, double reference) {
    }
}
