package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Full configuration and state snapshot used for server ↔ display equalization.
 *
 * @param status identity, health and live sensor readings of the device, read from {@code GET /api/status}
 * @param pinPolicy active panel PIN policy, read from {@code GET /api/config}
 * @param sensors sensor slots with their configuration and alarm state
 * @param users user accounts of the device, read from {@code GET /api/users}
 */
public record DeviceSnapshot(
    DeviceStatus status,
    PinPolicy pinPolicy,
    List<SimutSensor> sensors,
    List<SimutUser> users
) {
}
