package com.example.simut;

import com.fasterxml.jackson.core.JsonProcessingException;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Types;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import javax.sql.DataSource;

/**
 * Plain JDBC over the {@code jdbc/simut} pool. Every write that touches more than one statement runs in an explicit
 * transaction; a failure rolls everything back, so the database never shows half of a snapshot.
 */
public final class DeviceRepository {

    /** Rows per {@code executeBatch}: keeps a 256 KiB webhook body from becoming one huge protocol message. */
    private static final int BATCH_SIZE = 1000;

    public record DeviceRow(String uid, String host, int port, boolean useHttps, String cfgCrc,
                            String firmwareVersion, OffsetDateTime lastSyncAt) {
    }

    /** One value of one channel, e.g. {@code channel = "tSTM0001"}: the prefix (t, u, p, l) plus the device's id. */
    public record Reading(long ts, String channel, double value) {
    }

    /** One line of the device's second (alarm) line; {@code raw} keeps the original JSON object untouched. */
    public record AlarmEvent(long ts, int seq, String channelId, String code, Double val, Double lo, Double hi,
                             Long until, String user, String raw) {
    }

    public record SensorRow(int slot, boolean active, int typeCode, String typeName, String hwId, String rom,
                            String friendlyName, boolean alarmsActive, int maintRemainingSec, String limitsJson) {
    }

    @FunctionalInterface
    private interface SqlWork<T> {
        T run(Connection connection) throws SQLException;
    }

    private static final String DEVICE_COLUMNS =
        "SELECT uid, host, port, use_https, cfg_crc, firmware_version, last_sync_at FROM simut_devices";

    private final DataSource dataSource;

    public DeviceRepository(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    public List<DeviceRow> listDevices() throws SQLException {
        try (Connection c = dataSource.getConnection();
             PreparedStatement ps = c.prepareStatement(DEVICE_COLUMNS + " ORDER BY uid");
             ResultSet rs = ps.executeQuery()) {
            List<DeviceRow> devices = new ArrayList<>();
            while (rs.next()) {
                devices.add(deviceRow(rs));
            }
            return devices;
        }
    }

    /**
     * The device and the CRC the database knows for it ({@code cfgCrc}, {@code null} until the first equalization).
     * The webhook compares that CRC with the {@code X-SIMUT-Cfg} header it received.
     */
    public Optional<DeviceRow> findDevice(String uid) throws SQLException {
        try (Connection c = dataSource.getConnection();
             PreparedStatement ps = c.prepareStatement(DEVICE_COLUMNS + " WHERE uid = ?")) {
            ps.setString(1, uid);
            try (ResultSet rs = ps.executeQuery()) {
                return rs.next() ? Optional.of(deviceRow(rs)) : Optional.empty();
            }
        }
    }

    private static DeviceRow deviceRow(ResultSet rs) throws SQLException {
        String crc = rs.getString("cfg_crc");
        return new DeviceRow(
            rs.getString("uid"),
            rs.getString("host"),
            rs.getInt("port"),
            rs.getBoolean("use_https"),
            // CHAR(8) pads a shorter value with spaces; a padded CRC would never equal the header and every POST
            // would equalize again.
            crc == null ? null : crc.strip(),
            rs.getString("firmware_version"),
            rs.getObject("last_sync_at", OffsetDateTime.class));
    }

    /**
     * Stores the device's state as read, in one transaction: the CRC, firmware version and time on the device row,
     * and the sensors and users replaced as a whole. The CRC saved is the one INSIDE the snapshot
     * ({@code snapshot.status().cfgCrc()}), never the one of the webhook header that triggered the read: the display
     * may have changed again between the POST and the read, and the header would then hide that change.
     */
    public void saveSnapshot(String uid, DeviceSnapshot snapshot) throws SQLException {
        inTransaction(c -> {
            // The UPDATE goes first on purpose: it locks the device row until commit, so two writers for the same
            // device queue up here and the second one's DELETE already sees what the first one committed.
            try (PreparedStatement ps = c.prepareStatement(
                "UPDATE simut_devices SET cfg_crc = ?, firmware_version = ?, last_sync_at = now() WHERE uid = ?")) {
                ps.setString(1, snapshot.status().cfgCrc());
                ps.setString(2, blankToNull(snapshot.status().version()));
                ps.setString(3, uid);
                if (ps.executeUpdate() != 1) {
                    throw new SQLException("O aparelho " + uid + " não existe em simut_devices", "02000");
                }
            }
            replaceSensors(c, uid, snapshot.sensors());
            replaceUsers(c, uid, snapshot.users());
            return null;
        });
    }

    private static void replaceSensors(Connection c, String uid, List<SimutSensor> sensors) throws SQLException {
        try (PreparedStatement delete = c.prepareStatement("DELETE FROM simut_sensors WHERE device_uid = ?")) {
            delete.setString(1, uid);
            delete.executeUpdate();
        }
        try (PreparedStatement insert = c.prepareStatement(
            "INSERT INTO simut_sensors (device_uid, slot, active, type_code, type_name, hw_id, rom, friendly_name, "
                + "alarms_active, maint_rem_sec, limits_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?::jsonb)")) {
            for (SimutSensor s : sensors) {
                insert.setString(1, uid);
                insert.setInt(2, s.slot());
                insert.setBoolean(3, s.active());
                insert.setInt(4, s.typeCode());
                insert.setString(5, s.typeName());
                insert.setString(6, s.hwId());
                insert.setString(7, blankToNull(s.rom()));
                insert.setString(8, s.name());
                insert.setBoolean(9, s.alarmsActive());
                insert.setInt(10, s.maintRemainingSec());
                try {
                    insert.setString(11, Http.MAPPER.writeValueAsString(s.limits()));
                } catch (JsonProcessingException e) {
                    throw new SQLException("Limites do slot " + s.slot() + " não viram JSON", "22P02", e);
                }
                insert.addBatch();
            }
            insert.executeBatch();
        }
    }

    private static void replaceUsers(Connection c, String uid, List<SimutUser> users) throws SQLException {
        try (PreparedStatement delete = c.prepareStatement("DELETE FROM simut_users WHERE device_uid = ?")) {
            delete.setString(1, uid);
            delete.executeUpdate();
        }
        try (PreparedStatement insert = c.prepareStatement(
            "INSERT INTO simut_users (device_uid, simut_user_id, username, perms_mask, has_pin) "
                + "VALUES (?, ?, ?, ?, ?)")) {
            for (SimutUser u : users) {
                insert.setString(1, uid);
                insert.setInt(2, u.id());
                insert.setString(3, u.name());
                insert.setInt(4, u.perms());
                if (u.hasPin() == null) {
                    // Firmwares without a display (alpha/air) do not report it.
                    insert.setNull(5, Types.BOOLEAN);
                } else {
                    insert.setBoolean(5, u.hasPin());
                }
                insert.addBatch();
            }
            insert.executeBatch();
        }
    }

    /**
     * Stores telemetry values. {@code ON CONFLICT DO NOTHING} on the primary key (device, instant, channel) is what
     * makes a resent batch harmless: the device resends everything it did not see acknowledged.
     *
     * @return how many rows were new
     */
    public int saveReadings(String uid, List<Reading> readings) throws SQLException {
        return inTransaction(c -> {
            int inserted = 0;
            try (PreparedStatement ps = c.prepareStatement(
                "INSERT INTO simut_readings (device_uid, ts, channel, value) VALUES (?, ?, ?, ?) "
                    + "ON CONFLICT DO NOTHING")) {
                int pending = 0;
                for (Reading r : readings) {
                    ps.setString(1, uid);
                    ps.setObject(2, toTimestamp(r.ts()));
                    ps.setString(3, r.channel());
                    ps.setDouble(4, r.value());
                    ps.addBatch();
                    if (++pending == BATCH_SIZE) {
                        inserted += newRows(ps.executeBatch());
                        pending = 0;
                    }
                }
                if (pending > 0) {
                    inserted += newRows(ps.executeBatch());
                }
            }
            return inserted;
        });
    }

    /**
     * Stores the lines of the alarm line. The key includes the channel: the device numbers events with {@code seq},
     * which starts again at every boot, and this example does not assume that one counter serves all channels.
     *
     * @return how many rows were new
     */
    public int saveAlarmEvents(String uid, List<AlarmEvent> events) throws SQLException {
        return inTransaction(c -> {
            int inserted = 0;
            try (PreparedStatement ps = c.prepareStatement(
                "INSERT INTO simut_alarm_events (device_uid, ts, seq, channel_id, code, val, lo, hi, until_ts, "
                    + "username, raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?::jsonb) ON CONFLICT DO NOTHING")) {
                int pending = 0;
                for (AlarmEvent e : events) {
                    ps.setString(1, uid);
                    ps.setObject(2, toTimestamp(e.ts()));
                    ps.setInt(3, e.seq());
                    ps.setString(4, e.channelId());
                    ps.setString(5, e.code());
                    setDouble(ps, 6, e.val());
                    setDouble(ps, 7, e.lo());
                    setDouble(ps, 8, e.hi());
                    if (e.until() == null) {
                        ps.setNull(9, Types.TIMESTAMP_WITH_TIMEZONE);
                    } else {
                        ps.setObject(9, toTimestamp(e.until()));
                    }
                    ps.setString(10, e.user());
                    ps.setString(11, e.raw());
                    ps.addBatch();
                    if (++pending == BATCH_SIZE) {
                        inserted += newRows(ps.executeBatch());
                        pending = 0;
                    }
                }
                if (pending > 0) {
                    inserted += newRows(ps.executeBatch());
                }
            }
            return inserted;
        });
    }

    /** What the database holds for the device, with no call to it: the React front reads this, not the device. */
    public List<SensorRow> listSensors(String uid) throws SQLException {
        try (Connection c = dataSource.getConnection();
             PreparedStatement ps = c.prepareStatement(
                 "SELECT slot, active, type_code, type_name, hw_id, rom, friendly_name, alarms_active, "
                     + "maint_rem_sec, limits_json::text AS limits_json FROM simut_sensors "
                     + "WHERE device_uid = ? ORDER BY slot")) {
            ps.setString(1, uid);
            try (ResultSet rs = ps.executeQuery()) {
                List<SensorRow> sensors = new ArrayList<>();
                while (rs.next()) {
                    sensors.add(new SensorRow(
                        rs.getInt("slot"),
                        rs.getBoolean("active"),
                        rs.getInt("type_code"),
                        rs.getString("type_name"),
                        rs.getString("hw_id"),
                        rs.getString("rom"),
                        rs.getString("friendly_name"),
                        rs.getBoolean("alarms_active"),
                        rs.getInt("maint_rem_sec"),
                        rs.getString("limits_json")));
                }
                return sensors;
            }
        }
    }

    private <T> T inTransaction(SqlWork<T> work) throws SQLException {
        try (Connection c = dataSource.getConnection()) {
            boolean previous = c.getAutoCommit();
            c.setAutoCommit(false);
            try {
                T result = work.run(c);
                c.commit();
                return result;
            } catch (SQLException | RuntimeException e) {
                try {
                    c.rollback();
                } catch (SQLException rollbackFailure) {
                    e.addSuppressed(rollbackFailure);
                }
                throw e;
            } finally {
                try {
                    c.setAutoCommit(previous);
                } catch (SQLException ignored) {
                    // A broken connection is discarded by the pool when it is closed.
                }
            }
        }
    }

    /** Epoch seconds as the device sends them. pgjdbc takes {@code OffsetDateTime} for timestamptz, not Instant. */
    private static OffsetDateTime toTimestamp(long epochSeconds) {
        return OffsetDateTime.ofInstant(Instant.ofEpochSecond(epochSeconds), ZoneOffset.UTC);
    }

    private static void setDouble(PreparedStatement ps, int index, Double value) throws SQLException {
        if (value == null) {
            ps.setNull(index, Types.DOUBLE);
        } else {
            ps.setDouble(index, value);
        }
    }

    /** A conflicting row counts 0; drivers that cannot say (SUCCESS_NO_INFO, -2) count as none. */
    private static int newRows(int[] counts) {
        int rows = 0;
        for (int count : counts) {
            if (count > 0) {
                rows += count;
            }
        }
        return rows;
    }

    private static String blankToNull(String text) {
        return text == null || text.isBlank() ? null : text;
    }
}
