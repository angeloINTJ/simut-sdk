package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Device identity, health, and live sensor readings from {@code GET /api/status}.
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
    /** Live reading for an active sensor slot. {@code tempVal} is a {@link Number} or String ("Error"/"--"). */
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
