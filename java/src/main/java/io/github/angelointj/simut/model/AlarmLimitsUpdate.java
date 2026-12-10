package io.github.angelointj.simut.model;

/**
 * Live update payload for a sensor slot in {@code alarms.sensors[]}.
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
    public static Builder forSlot(int slot) {
        return new Builder(slot);
    }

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

        public Builder temp(double min, double max) {
            this.temp = ChannelLimit.of(min, max);
            return this;
        }

        public Builder temp(ChannelLimit limit) {
            this.temp = limit;
            return this;
        }

        public Builder hum(double min, double max) {
            this.hum = ChannelLimit.of(min, max);
            return this;
        }

        public Builder hum(ChannelLimit limit) {
            this.hum = limit;
            return this;
        }

        public Builder press(double min, double max) {
            this.press = ChannelLimit.of(min, max);
            return this;
        }

        public Builder press(ChannelLimit limit) {
            this.press = limit;
            return this;
        }

        public Builder lux(double min, double max) {
            this.lux = ChannelLimit.of(min, max);
            return this;
        }

        public Builder lux(ChannelLimit limit) {
            this.lux = limit;
            return this;
        }

        public Builder active(boolean active) {
            this.active = active;
            return this;
        }

        public Builder maintSeconds(int seconds) {
            this.maintSeconds = seconds;
            return this;
        }

        public AlarmLimitsUpdate build() {
            return new AlarmLimitsUpdate(slot, temp, hum, press, lux, active, maintSeconds);
        }
    }
}
