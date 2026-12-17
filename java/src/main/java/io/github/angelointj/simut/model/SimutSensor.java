package io.github.angelointj.simut.model;

import java.util.List;
import java.util.Map;

/**
 * Combined sensor slot configuration and live alarm/maintenance state
 * (merged from {@code GET /api/sensors} and {@code GET /api/alarms}).
 *
 * @param slot the sensor slot index
 * @param active whether the slot is active
 * @param typeCode the sensor type code, 0 when there is no sensor
 * @param typeName the sensor type name, falling back to {@code "NONE"} (type 0) or {@code "UNKNOWN"} when absent from the type table
 * @param pins the 4 pins of the slot
 * @param rom the sensor ROM code: 16 hex digits on firmware ({@code "0000000000000000"} when a slot has no ROM), or empty if omitted
 * @param hwId the sensor hardware identifier, empty when absent
 * @param name the sensor name, empty when absent
 * @param alarmsActive whether the alarm of the slot is switched on, not whether a sensor is present
 * @param limits the {@link ChannelLimit} of each channel, keyed by {@code temp} (°C), {@code hum} (% RH),
 *     {@code press} (hPa) or {@code lux} (lx); the firmware sends all four for every slot
 * @param maintRemainingSec the seconds left in the maintenance window, 0 when there is no window
 */
public record SimutSensor(
    int slot,
    boolean active,
    int typeCode,
    String typeName,
    List<Integer> pins,
    String rom,
    String hwId,
    String name,
    boolean alarmsActive,
    Map<String, ChannelLimit> limits,
    int maintRemainingSec
) {
}
