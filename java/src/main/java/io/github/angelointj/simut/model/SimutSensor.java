package io.github.angelointj.simut.model;

import java.util.List;
import java.util.Map;

/**
 * Combined sensor slot configuration and live alarm/maintenance state
 * (merged from {@code GET /api/sensors} and {@code GET /api/alarms}).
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
