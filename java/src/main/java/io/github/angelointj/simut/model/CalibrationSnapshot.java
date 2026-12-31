package io.github.angelointj.simut.model;

import io.github.angelointj.simut.model.SensorDetail.CalibrationPoint;

import java.util.List;

/**
 * Live calibration state from {@code GET /api/calib}.
 * @param ntpSynced whether the device clock is trusted
 * @param version stored calibration version, which may advance without a trusted clock
 * @param uid device serial
 * @param sensors active slots with their calibration channels
 */
public record CalibrationSnapshot(boolean ntpSynced, long version, String uid, List<Sensor> sensors) {
    /** Makes a defensive copy of the sensor list. */
    public CalibrationSnapshot {
        sensors = List.copyOf(sensors);
    }

    /**
     * Calibration and identity of an active slot.
     * @param slot sensor slot
     * @param gpio first pin
     * @param rom probe ROM as reported by the device
     * @param hwId hardware identifier
     * @param name display name
     * @param blocked whether missing or incomplete calibration prevents readings, null before v3.4.0-pro
     * @param channels channels present on this sensor
     */
    public record Sensor(int slot, int gpio, String rom, String hwId, String name,
                         Boolean blocked, List<Channel> channels) {
        /** Makes a defensive copy of the channel list. */
        public Sensor {
            channels = List.copyOf(channels);
        }
    }

    /**
     * One calibration channel. Bounds apply to calibration points, independently of alarm limits.
     * @param index device channel number
     * @param key quantity key
     * @param unit display unit
     * @param decimals display precision
     * @param label translation key
     * @param value calibrated reading, null if unavailable
     * @param rawValue uncorrected reading, null if unavailable
     * @param offset correction at the current reading
     * @param min minimum accepted value
     * @param max maximum accepted value
     * @param mode interpolation mode
     * @param points raw and reference pairs
     */
    public record Channel(int index, String key, String unit, int decimals, String label, Double value,
                          Double rawValue, double offset, double min, double max, String mode,
                          List<CalibrationPoint> points) {
        /** Makes a defensive copy of the point list. */
        public Channel {
            points = List.copyOf(points);
        }
    }
}
