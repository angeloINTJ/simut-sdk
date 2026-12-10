package io.github.angelointj.simut.model;

/**
 * Live update payload for a sensor slot in {@code alarms.sensors[]}.
 *
 * @param slot sensor slot, from 0 to 15
 * @param temp temperature limits in °C, or {@code null} to leave them out of the payload and keep the device limits
 * @param hum humidity limits in % RH, or {@code null} to leave them out of the payload and keep the device limits
 * @param press pressure limits in hPa, or {@code null} to leave them out of the payload and keep the device limits
 * @param lux light limits in lx, or {@code null} to leave them out of the payload and keep the device limits
 * @param active {@code true} or {@code false} to switch the slot's alarm on or off,
 *     or {@code null} to leave it out of the payload and keep the device value
 * @param maintSeconds maintenance window in seconds, from 0 to
 *     {@link io.github.angelointj.simut.SimutClient#MAINT_MAX_SEC} (30 days) where 0 closes the window,
 *     or {@code null} to leave it out of the payload and keep the device value
 */
public record AlarmLimitsUpdate(
    int slot,
    ChannelLimit temp,
    ChannelLimit hum,
    ChannelLimit press,
    ChannelLimit lux,
    Boolean active,
    Integer maintSeconds
) {
    /**
     * Creates a builder for the alarm update of one sensor slot.
     *
     * @param slot sensor slot, from 0 to 15
     * @return a builder with no limits set
     */
    public static Builder forSlot(int slot) {
        return new Builder(slot);
    }

    /** Builder of {@link AlarmLimitsUpdate}; a value left unset stays out of the payload, so the device keeps it. */
    public static final class Builder {
        private final int slot;
        private ChannelLimit temp;
        private ChannelLimit hum;
        private ChannelLimit press;
        private ChannelLimit lux;
        private Boolean active;
        private Integer maintSeconds;

        private Builder(int slot) {
            this.slot = slot;
        }

        /**
         * Sets the temperature limits of the slot.
         *
         * @param min lower limit in °C
         * @param max upper limit in °C
         * @return this builder
         */
        public Builder temp(double min, double max) {
            this.temp = ChannelLimit.of(min, max);
            return this;
        }

        /**
         * Sets the temperature limits of the slot; a {@code null} side of the pair keeps that side on the device.
         *
         * @param limit temperature limits in °C
         * @return this builder
         */
        public Builder temp(ChannelLimit limit) {
            this.temp = limit;
            return this;
        }

        /**
         * Sets the humidity limits of the slot.
         *
         * @param min lower limit in % RH
         * @param max upper limit in % RH
         * @return this builder
         */
        public Builder hum(double min, double max) {
            this.hum = ChannelLimit.of(min, max);
            return this;
        }

        /**
         * Sets the humidity limits of the slot; a {@code null} side of the pair keeps that side on the device.
         *
         * @param limit humidity limits in % RH
         * @return this builder
         */
        public Builder hum(ChannelLimit limit) {
            this.hum = limit;
            return this;
        }

        /**
         * Sets the pressure limits of the slot.
         *
         * @param min lower limit in hPa
         * @param max upper limit in hPa
         * @return this builder
         */
        public Builder press(double min, double max) {
            this.press = ChannelLimit.of(min, max);
            return this;
        }

        /**
         * Sets the pressure limits of the slot; a {@code null} side of the pair keeps that side on the device.
         *
         * @param limit pressure limits in hPa
         * @return this builder
         */
        public Builder press(ChannelLimit limit) {
            this.press = limit;
            return this;
        }

        /**
         * Sets the light limits of the slot.
         *
         * @param min lower limit in lx
         * @param max upper limit in lx
         * @return this builder
         */
        public Builder lux(double min, double max) {
            this.lux = ChannelLimit.of(min, max);
            return this;
        }

        /**
         * Sets the light limits of the slot; a {@code null} side of the pair keeps that side on the device.
         *
         * @param limit light limits in lx
         * @return this builder
         */
        public Builder lux(ChannelLimit limit) {
            this.lux = limit;
            return this;
        }

        /**
         * Switches the alarm of the slot on or off.
         *
         * @param active {@code true} to switch the alarm on, {@code false} to switch it off
         * @return this builder
         */
        public Builder active(boolean active) {
            this.active = active;
            return this;
        }

        /**
         * Sets the maintenance window of the slot; 0 closes the window.
         *
         * @param seconds window length in seconds, from 0 to
         *     {@link io.github.angelointj.simut.SimutClient#MAINT_MAX_SEC} (30 days)
         * @return this builder
         */
        public Builder maintSeconds(int seconds) {
            this.maintSeconds = seconds;
            return this;
        }

        /**
         * Builds the update from the values set so far.
         *
         * @return the update; whatever was not set stays {@code null} and is left out of the payload
         */
        public AlarmLimitsUpdate build() {
            return new AlarmLimitsUpdate(slot, temp, hum, press, lux, active, maintSeconds);
        }
    }
}
