package io.github.angelointj.simut.model;

/**
 * Hardware probe detected by {@code POST /api/action?op=sensor_scan}.
 *
 * @param pin the GPIO pin of the sensor, or 255 for an I2C part with no single GPIO
 * @param typeCode the sensor type: 1 DS18B20, 2 DHT22, 3 BME280 or 5 BMP280
 * @param rom the ROM code as 16 hex digits, present only for DS18B20 and empty for the other types
 * @param name the sensor name, empty when absent
 * @param sda the I2C SDA pin, present only when the sensor is on a bus, otherwise {@code null}
 * @param scl the I2C SCL pin, present only when the sensor is on a bus, otherwise {@code null}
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
