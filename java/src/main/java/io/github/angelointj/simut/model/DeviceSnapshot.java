package io.github.angelointj.simut.model;

import java.util.List;

/**
 * Full configuration and state snapshot used for server ↔ display equalization.
 */
public record DeviceSnapshot(
    DeviceStatus status,
    PinPolicy pinPolicy,
    List<SimutSensor> sensors,
    List<SimutUser> users
) {
}
