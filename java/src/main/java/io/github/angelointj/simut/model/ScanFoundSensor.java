package io.github.angelointj.simut.model;

/**
 * Hardware probe detected by {@code POST /api/action?op=sensor_scan}.
 */
public record ScanFoundSensor(
    int pin,
    int typeCode,
    String rom,
    String name,
    Integer sda,
    Integer scl
) {
}
