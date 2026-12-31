package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutPasswordChangeRequiredException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CommitResult.IssuedCredential;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.ScanFoundSensor;
import io.github.angelointj.simut.model.SensorDetail;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;
import io.github.angelointj.simut.model.TerminalSnapshot;

import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;

/**
 * Hardware bench verification suite for {@link SimutClient} and {@link SimutClientRegistry}.
 * Reads target URL and ephemeral credentials from environment variables (never prints secrets).
 */
public final class SimutBenchVerificationTest {

    public static void main(String[] args) throws Exception {
        URI baseUri = URI.create(requireEnv("SIMUT_BENCH_URL"));
        String adminOtp = requireEnv("SIMUT_BENCH_ADMIN_OTP");
        String newAdminPass = requireEnv("SIMUT_BENCH_NEW_ADMIN_PASS");
        String serverPass = requireEnv("SIMUT_BENCH_SERVER_PASS");
        // The board's serial (GET /api/login_init "serial", = sys.uid): the suite is not tied to one board.
        String benchUid = requireEnv("SIMUT_BENCH_UID");

        Duration reqTimeout = Duration.ofSeconds(15);
        Duration pollInterval = Duration.ofSeconds(2);
        Duration rebootTimeout = Duration.ofSeconds(60);

        String serverOtp;
        // 1. Admin login with serial OTP -> 409 check -> forced password change -> create "server"
        SimutConfig adminCfg = new SimutConfig(baseUri, "admin", adminOtp, reqTimeout, 4, pollInterval, rebootTimeout);
        try (SimutClient admin = new SimutClient(adminCfg)) {
            assertTrue(!admin.login(), "Admin after serial reset must redirect to /force_chpass");
            boolean got409 = false;
            try {
                admin.setAlarmEnabled(0, false);
            } catch (SimutPasswordChangeRequiredException ex) {
                got409 = true;
            }
            assertTrue(got409, "Write before forced password change must throw 409");
            admin.changeForcedPassword(newAdminPass);

            String ver = admin.getStatus().version();
            assertTrue(!ver.isEmpty(), "The board must report its firmware version (sys.ver)");
            if (atLeast(ver, 3, 3, 0)) {
                // Do not restart a shared capture or print its content.
                admin.getDashboardLayout();
                admin.getTerminal(TerminalSnapshot.Channel.SYSLOG, 0);
                admin.getTerminal(TerminalSnapshot.Channel.TEL, 0);
                if (atLeast(ver, 3, 3, 1)) {
                    admin.getTerminal(TerminalSnapshot.Channel.MEM, 0);
                    admin.getTerminal(TerminalSnapshot.Channel.FLASH, 0);
                }
                System.out.println("BENCH OK: dashboard layout and terminal channels readable");
            }
            if (atLeast(ver, 3, 1, 0)) {
                // v3.1.0-pro brings the server account (7433, a password nobody knows): the admin adds CALIB and resets it,
                // as MANUAL §2 says. Creating it by name is refused there (users.name).
                SimutUser fixed = admin.listUsers().stream().filter(u -> "server".equals(u.name())).findFirst()
                    .orElseThrow(() -> new AssertionError(ver + " must list a server account"));
                assertTrue(fixed.perms() == SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT || fixed.perms() == SimutPermissions.SERVICE_ACCOUNT_WITH_CALIB,
                    "server must hold 7433 or 7945, got " + fixed.perms());
                admin.setUserPermissions(fixed.id(), SimutPermissions.SERVICE_ACCOUNT_WITH_CALIB);
                IssuedCredential first = admin.resetUserPassword(fixed.id());
                assertTrue("server".equals(first.username()) && first.password().length() == 8, "one-time password for server");
                serverOtp = first.password();
            } else {
                CreatedUser srv = admin.createUser("server", SimutPermissions.SERVICE_ACCOUNT_WITH_CALIB, null);
                assertTrue("server".equals(srv.username()), "Created service user must be 'server'");
                assertTrue(srv.temporaryPassword().length() == 8, "Temp password must be 8 chars");
                serverOtp = srv.temporaryPassword();
            }
        }
        System.out.println("BENCH STEP 1 OK: admin forced chpass + 'server' ready (perms=7945)");

        // 2. Login as "server" -> forced password change -> full read/write/reboot verification
        SimutConfig srvInitCfg = new SimutConfig(baseUri, "server", serverOtp, reqTimeout, 4, pollInterval, rebootTimeout);
        try (SimutClient srv = new SimutClient(srvInitCfg)) {
            assertTrue(!srv.login(), "New 'server' account must redirect to /force_chpass");
            srv.changeForcedPassword(serverPass);

            DeviceSnapshot snap = srv.fetchSnapshot();
            DeviceStatus st = snap.status();
            PinPolicy pol = snap.pinPolicy();
            System.out.println("BENCH DEVICE: uid=" + st.uid() + " ver=" + st.version()
                + " env=" + st.env() + " cfg=" + st.cfgCrc()
                + " pinPolicy=(min=" + pol.minLen() + ",max=" + pol.maxLen()
                + ",kb=" + pol.keypad() + ",alpha=" + pol.alphabet() + ")");

            // Build a valid PIN matching the hardware's active PinPolicy
            String pin1 = "4".repeat(Math.max(4, pol.minLen() - 1)) + "7";
            String pin2 = "8".repeat(Math.max(4, pol.minLen() - 1)) + "9";

            // 3. Users, PIN, duplicate PIN, forced + voluntary password change, reset, perms update, delete
            CreatedUser op = srv.createUser("sdkop", SimutPermissions.PANEL_OPERATOR, pin1);
            assertTrue(!op.pinRejected(), "Valid PIN must be accepted on hardware");

            CreatedUser op2 = srv.createUser("sdkop2", SimutPermissions.PANEL_OPERATOR, pin1);
            assertTrue(op2.pinRejected(), "Duplicate PIN must set pinRejected=true on hardware");

            SimutConfig opCfg = new SimutConfig(baseUri, "sdkop", op.temporaryPassword(), reqTimeout, 4, pollInterval, rebootTimeout);
            try (SimutClient opClient = new SimutClient(opCfg)) {
                assertTrue(!opClient.login(), "New user 'sdkop' must redirect to /force_chpass");
                opClient.changeForcedPassword("senhã123");
            }
            srv.changePassword("sdkop", "senhã123", "BenchPass42");
            try (SimutClient opClient2 = new SimutClient(
                new SimutConfig(baseUri, "sdkop", "BenchPass42", reqTimeout, 4, pollInterval, rebootTimeout))) {
                assertTrue(opClient2.login(), "Login with new voluntary password must succeed");
            }

            List<SimutUser> users = srv.listUsers();
            int opId = users.stream().filter(u -> "sdkop".equals(u.name())).findFirst().orElseThrow().id();
            int op2Id = users.stream().filter(u -> "sdkop2".equals(u.name())).findFirst().orElseThrow().id();

            srv.clearUserPin(opId);
            srv.setUserPin(opId, pin2);
            IssuedCredential reset = srv.resetUserPassword(opId);
            assertTrue(reset.password().length() == 8, "Reset must return new 8-char password");
            CreatedUser opUpdated = srv.updateUserPermissions(opId, "sdkop", SimutPermissions.PANEL_OPERATOR_LIMITS, pin2);
            assertTrue(!opUpdated.pinRejected(), "Re-created user PIN must succeed");
            int opUpdatedId = srv.listUsers().stream().filter(u -> "sdkop".equals(u.name())).findFirst().orElseThrow().id();
            String fw = st.version();
            if (atLeast(fw, 3, 1, 0)) {
                // v3.1.0-pro: perm changes the bits and keeps the PIN; the server adds only bits it holds (7945 has no
                // FILE_READ), never touches slot 0 or itself, and nobody deletes it, gives it a PIN or takes its name.
                srv.setUserPermissions(opUpdatedId, SimutPermissions.PANEL_OPERATOR);
                SimutUser afterPerm = srv.listUsers().stream().filter(u -> u.id() == opUpdatedId).findFirst().orElseThrow();
                assertTrue(afterPerm.perms() == SimutPermissions.PANEL_OPERATOR && Boolean.TRUE.equals(afterPerm.hasPin()),
                    "perm must change the bits and keep the PIN: " + afterPerm);
                int serverId = srv.listUsers().stream().filter(u -> "server".equals(u.name())).findFirst().orElseThrow().id();
                expectRefused(() -> srv.setUserPermissions(opUpdatedId, SimutPermissions.PANEL_OPERATOR | SimutPermissions.FILE_READ),
                    "users.perms", "a bit the server lacks");
                expectRefused(() -> srv.setUserPermissions(0, SimutPermissions.PANEL_OPERATOR), "users.id", "perm on the admin");
                expectRefused(() -> srv.setUserPermissions(serverId, SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT), "users.id",
                    "perm on itself");
                expectRefused(() -> srv.deleteUser(serverId), "users.id", "deleting server");
                expectRefused(() -> srv.setUserPin(serverId, pin1), "users.id", "a PIN for server");
                expectRefused(() -> srv.createUser("SERVER", SimutPermissions.PANEL_OPERATOR, null), "users.name", "a second server");
                System.out.println("BENCH STEP 2b OK (" + fw + "): perm kept the PIN; users.perms, users.id x4 and users.name refused");
            } else {
                String msg = expectRefused(() -> srv.setUserPermissions(opUpdatedId, SimutPermissions.PANEL_OPERATOR), "users.type",
                    "perm on " + fw);
                assertTrue(msg.contains("older than v3.1.0-pro"), "users.type must name the firmware: " + msg);
                System.out.println("BENCH STEP 2b OK (" + fw + "): perm refused with users.type");
            }
            srv.deleteUser(opUpdatedId);
            srv.deleteUser(op2Id);
            System.out.println("BENCH STEP 2 OK: users, PIN, duplicate PIN, chpass (Latin-1), reset, perms, delete");

            // 4. /api/sensors 403 auto-relogin after external session eviction
            SimutConfig srvLiveCfg = new SimutConfig(baseUri, "server", serverPass, reqTimeout, 4, pollInterval, rebootTimeout);
            try (SimutClient evictor = new SimutClient(srvLiveCfg)) {
                evictor.login();
            }
            List<SimutSensor> sensorsAfterEvict = srv.listSensors();
            int slotCount = sensorsAfterEvict.size();
            assertTrue(slotCount == 11 || slotCount == 16, "Expected 11 or 16 slots after auto-relogin, got " + slotCount);
            System.out.println("BENCH STEP 3 OK: /api/sensors 403 auto-relogin verified (" + slotCount + " slots)");

            // 5. Live alarm limits & maintenance window
            SimutSensor firstActive = sensorsAfterEvict.stream()
                .filter(s -> s.active() && !"UNKNOWN".equals(s.typeName()))
                .findFirst()
                .orElseGet(() -> sensorsAfterEvict.stream().filter(SimutSensor::active).findFirst().orElseThrow());
            int slot = firstActive.slot();
            if (atLeast(st.version(), 3, 2, 5)) {
                assertTrue(st.mcuTempC() != null, "Expected sys.mcut on firmware " + st.version());
                SensorDetail detail = srv.getSensorDetail(slot);
                assertTrue(detail.slot() == slot, "getSensorDetail slot mismatch: " + detail.slot());
                if (atLeast(st.version(), 3, 4, 0)) {
                    var calibration = srv.getCalibration();
                    var sensor = calibration.sensors().stream().filter(s -> s.slot() == slot).findFirst().orElseThrow();
                    assertTrue(st.uid().equals(calibration.uid()), "Calibration serial mismatch");
                    assertTrue(Boolean.valueOf(detail.calibrationBlocked()).equals(sensor.blocked()),
                        "Calibration flag mismatch for slot " + slot);
                }
                if (atLeast(st.version(), 3, 2, 6) && !detail.errorState() && detail.bufferCount() > 0) {
                    assertTrue(detail.totalReadings() > 0, "Expected tot > 0 on healthy sensor in " + st.version() + ": " + detail);
                }
                System.out.println("BENCH STEP 3b OK: getSensorDetail(" + slot + ") tot=" + detail.totalReadings()
                    + " mcuTempC=" + st.mcuTempC());
            }
            ChannelLimit origTemp = firstActive.limits().get("temp");
            boolean origAlarmsActive = firstActive.alarmsActive();
            String origName = firstActive.name();
            String origHwId = firstActive.hwId();

            CommitResult almRes = srv.updateAlarms(List.of(
                AlarmLimitsUpdate.forSlot(slot).temp(1.5, 39.5).active(true).maintSeconds(120).build()
            ));
            assertTrue(!almRes.reboot(), "Alarms + maint must apply live without reboot");
            SimutSensor updatedSlot = srv.listSensors().get(slot);
            assertTrue(updatedSlot.maintRemainingSec() > 0, "Maintenance window must be active on hardware");

            srv.updateAlarms(List.of(
                AlarmLimitsUpdate.forSlot(slot).temp(origTemp).active(origAlarmsActive).maintSeconds(0).build()
            ));
            System.out.println("BENCH STEP 4 OK: live alarm limits + maintenance on slot " + slot);

            // 6. Hardware sensor scan
            List<ScanFoundSensor> scanned = srv.scanSensors(Duration.ofSeconds(25));
            System.out.println("BENCH STEP 5 OK: sensor_scan found " + scanned.size() + " probes");

            // 7. Live DS18B20 rename via /api/calib + non-ROM sensor rename with real reboot
            SimutSensor ds18 = sensorsAfterEvict.stream()
                .filter(s -> s.active() && s.typeCode() == 1 && !s.rom().isEmpty() && !s.rom().equals("0000000000000000"))
                .findFirst()
                .orElse(null);
            String origDs18Name = ds18 != null ? ds18.name() : null;
            if (ds18 != null) {
                String crcBeforeCal = srv.getStatus().cfgCrc();
                srv.renameSensorsLive(Map.of(ds18.slot(), "SDK Calib Live"));
                assertTrue("SDK Calib Live".equals(srv.listSensors().get(ds18.slot()).name()),
                    "Live /api/calib rename must reflect immediately");
                assertTrue(!srv.getStatus().cfgCrc().equals(crcBeforeCal),
                    "cfgCrc must change after /api/calib rename");
                System.out.println("BENCH STEP 6a OK: renameSensorsLive (/api/calib) on DS18B20 slot " + ds18.slot());
            }

            SimutSensor nonRom = sensorsAfterEvict.stream()
                .filter(s -> s.active() && (s.rom().isEmpty() || s.rom().equals("0000000000000000")))
                .findFirst()
                .orElse(null);
            if (nonRom != null) {
                int nrSlot = nonRom.slot();
                String nrOrigName = nonRom.name();
                String nrOrigHwId = nonRom.hwId();
                String crcBefore = srv.getStatus().cfgCrc();
                CommitResult ren = srv.renameSensors(Map.of(nrSlot, "SDK Bench Test"), true);
                assertTrue(ren.reboot(), "Sensor rename must trigger reboot on hardware");
                assertTrue(ren.rebootFor().contains("slots"), "reboot_for must contain slots");

                DeviceStatus stAfter = srv.getStatus();
                SimutSensor renamed = srv.listSensors().get(nrSlot);
                assertTrue("SDK Bench Test".equals(renamed.name()), "Renamed sensor mismatch: " + renamed.name());
                assertTrue(nrOrigHwId.equals(renamed.hwId()), "hwId must remain unchanged");
                assertTrue(!stAfter.cfgCrc().equals(crcBefore),
                    "cfgCrc must change after rename (before=" + crcBefore + ", after=" + stAfter.cfgCrc() + ")");
                if (ds18 != null) {
                    assertTrue("SDK Calib Live".equals(srv.listSensors().get(ds18.slot()).name()),
                        "DS18B20 /api/calib rename must survive reboot");
                }
                srv.renameSensors(Map.of(nrSlot, nrOrigName), true);
                System.out.println("BENCH STEP 6b OK: renameSensors + real hardware reboot + restore on slot " + nrSlot);
            }
            if (ds18 != null) {
                srv.renameSensorsLive(Map.of(ds18.slot(), origDs18Name));
            }
        }

        // 8. SimutClientRegistry lifecycle
        try (SimutClientRegistry reg = new SimutClientRegistry()) {
            SimutClient c = reg.register(benchUid,
                new SimutConfig(baseUri, "server", serverPass, reqTimeout, 4, pollInterval, rebootTimeout));
            assertTrue(benchUid.equals(c.getStatus().uid()), "Registry client uid mismatch");
        }
        System.out.println("ALL HARDWARE BENCH SDK TESTS PASSED.");
    }

    private static String requireEnv(String key) {
        String v = System.getenv(key);
        if (v == null || v.isEmpty()) {
            throw new IllegalStateException("Missing required env var: " + key);
        }
        return v;
    }

    /** Runs the call, which the board must refuse with {@code field} among the rejected ones, and returns the message. */
    private static String expectRefused(Runnable call, String field, String what) {
        try {
            call.run();
        } catch (SimutException.SimutRejectedException ex) {
            assertTrue(ex.getRejectedFields().contains(field), what + ": expected " + field + ", got " + ex.getRejectedFields());
            return ex.getMessage();
        }
        throw new AssertionError(what + ": expected a refusal with " + field);
    }

    /** Whether a firmware version such as {@code "3.1.0-pro"} is at least {@code major.minor.patch}. */
    private static boolean atLeast(String ver, int major, int minor, int patch) {
        String[] parts = ver.split("-", 2)[0].split("\\.");
        int[] have = new int[3];
        for (int i = 0; i < 3 && i < parts.length; i++) {
            have[i] = Integer.parseInt(parts[i]);
        }
        int[] want = {major, minor, patch};
        for (int i = 0; i < 3; i++) {
            if (have[i] != want[i]) {
                return have[i] > want[i];
            }
        }
        return true;
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
