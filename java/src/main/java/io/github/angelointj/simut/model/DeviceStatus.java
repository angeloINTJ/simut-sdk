package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Device identity, health, and live sensor readings from {@code GET /api/status}.
 *
 * @param uid the device serial, the same value as the {@code X-SIMUT-Uid} header (never empty: the SDK refuses an
 *     answer without it)
 * @param name the device name, empty when absent
 * @param version the firmware version, for example {@code "3.0.4-pro"}, empty when absent
 * @param env the firmware build environment, for example {@code "release"} or {@code "releasetwo"},
 *     empty when absent
 * @param cfgCrc the CRC-32 of the device configuration as 8 upper-case hex digits, the same value as the
 *     {@code X-SIMUT-Cfg} header (never empty: the SDK refuses an answer without it)
 * @param ip the device IP address, empty when absent
 * @param uptimeMs the device uptime in milliseconds
 * @param pendingTelemetry the estimated number of telemetry records waiting to be sent, or -1 when the device
 *     has no telemetry manager
 * @param ntpSynced {@code true} when NTP or a manual setting made the clock trustworthy
 * @param sensors the {@link LiveReading} of each active sensor slot
 */
public record DeviceStatus(
    String uid,
    String name,
    String version,
    String env,
    String cfgCrc,
    String ip,
    long uptimeMs,
    int pendingTelemetry,
    boolean ntpSynced,
    List<LiveReading> sensors
) {
    /**
     * Live reading for an active sensor slot. {@code tempVal} is a {@link Number} or String ("Error"/"--").
     *
     * @param slot the sensor slot index, or -1 when the firmware cannot match the reading to a slot
     * @param gpio the first pin of the sensor
     * @param hwId the sensor hardware identifier, empty when absent
     * @param name the sensor name, empty when absent
     * @param type the sensor type name, empty when absent
     * @param tempVal the mean temperature in °C as a {@link Number}, or the String {@code "Error"}
     *     (sensor in error) or {@code "--"} (non-finite value)
     * @param hum the humidity in % RH, or {@code null} when the sensor type has no humidity channel
     *     or the sensor is in error
     * @param press the pressure in hPa, or {@code null} when the sensor type has no pressure channel
     *     or the sensor is in error
     */
    public record LiveReading(
        int slot,
        int gpio,
        String hwId,
        String name,
        String type,
        Object tempVal,
        Double hum,
        Double press
    ) {
    }
}
