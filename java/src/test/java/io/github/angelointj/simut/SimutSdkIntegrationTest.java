package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutPasswordChangeRequiredException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CommitResult.IssuedCredential;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.ScanFoundSensor;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/**
 * End-to-end integration test suite running against simulator/simut_sim.py.
 */
public final class SimutSdkIntegrationTest {
    private static final HttpClient RAW_HTTP = HttpClient.newHttpClient();

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("Usage: SimutSdkIntegrationTest <simulator-base-url>");
            System.exit(2);
        }
        URI baseUri = URI.create(args[0]);
        testJsonUtf8();
        testUsersPinAndPasswordFlows(baseUri);
        testSensors403AutoReloginAndUserMgrOnly(baseUri);
        testSensorsAlarmsBusyRetryAndReboot(baseUri);
        testAlarmLimitsFromArithmeticReachTheDevice(baseUri);
        testForcedPasswordChangeAfterTheSessionWasTaken(baseUri);
        testSlotWithoutAnActiveSensorIsIgnoredWithA200(baseUri);
        testRegistryAndConfigEqualization(baseUri);
        testRegistryCompletionOrderAndClientReplacement(baseUri);
        testNtpNotSyncedAndDryRunSession(baseUri);
        System.out.println("ALL JAVA SDK INTEGRATION TESTS PASSED.");
    }

    private static void testJsonUtf8() {
        String encoded = SimutJson.stringify(Map.of("name", "Câmara São João çãõ"));
        assertTrue(encoded.contains("Câmara São João çãõ"), "UTF-8 must be direct without \\uXXXX: " + encoded);
        assertTrue(!encoded.contains("\\u"), "Must not emit \\u escapes: " + encoded);
    }

    private static void testUsersPinAndPasswordFlows(URI baseUri) throws Exception {
        resetSim(baseUri);
        SimutConfig srvCfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));

        try (SimutClient srv = new SimutClient(srvCfg)) {
            assertTrue(srv.login(), "Service login should succeed without forced change");

            // Create user with panel permissions + SYS_CONFIG + PIN
            CreatedUser joao = srv.createUser("joao",
                SimutPermissions.PANEL_OPERATOR | SimutPermissions.SYS_CONFIG, "482913");
            assertTrue(joao.username().equals("joao"), "Created username mismatch");
            assertTrue(!joao.pinRejected(), "PIN should be accepted");
            assertTrue(joao.temporaryPassword().length() == 8, "Temp password must be 8 chars");

            // Duplicate PIN -> pinRejected=true, account created with temp password
            CreatedUser maria = srv.createUser("maria", SimutPermissions.PANEL_OPERATOR, "482913");
            assertTrue(maria.pinRejected(), "Duplicate PIN must set pinRejected=true");
            assertTrue(maria.temporaryPassword().length() == 8, "Temp password must still be returned");

            // Login as joao -> mustChangePassword -> 409 on write -> changeForcedPassword (accented Latin-1)
            SimutConfig joaoCfg = new SimutConfig(baseUri, "joao", joao.temporaryPassword(),
                Duration.ofSeconds(5), 2, Duration.ofMillis(100), Duration.ofSeconds(5));
            try (SimutClient joaoClient = new SimutClient(joaoCfg)) {
                assertTrue(!joaoClient.login(), "First login must redirect to /force_chpass");
                boolean got409 = false;
                try {
                    joaoClient.setAlarmEnabled(0, false);
                } catch (SimutPasswordChangeRequiredException ex) {
                    got409 = true;
                }
                assertTrue(got409, "Write before forced password change must throw SimutPasswordChangeRequiredException");
                joaoClient.changeForcedPassword("senhã123");
            }

            // Voluntary password change using Latin-1 accented old password
            srv.changePassword("joao", "senhã123", "NovaSenha42");

            // Enable alphanumeric PIN policy and test uppercase normalization
            srv.commitAll("{\"sys\":{\"pin_min\":6,\"pin_kb\":2,\"pin_alpha\":1}}", false, false, false);
            PinPolicy pol = srv.getPinPolicy();
            assertTrue(pol.alphabet() == 1 && pol.minLen() == 6 && pol.maxLen() == 12, "PinPolicy mismatch");

            List<SimutUser> users = srv.listUsers();
            int mariaId = users.stream().filter(u -> u.name().equals("maria")).findFirst().orElseThrow().id();
            int joaoId = users.stream().filter(u -> u.name().equals("joao")).findFirst().orElseThrow().id();

            srv.setUserPin(mariaId, "abc123"); // normalized to ABC123
            srv.clearUserPin(mariaId);

            // Reset & update permissions & delete
            IssuedCredential resetCred = srv.resetUserPassword(joaoId);
            assertTrue(resetCred.password().length() == 8, "Reset must return new 8-char password");

            CreatedUser joao2 = srv.updateUserPermissions(joaoId, "joao", SimutPermissions.PANEL_OPERATOR_LIMITS, "998877");
            assertTrue(!joao2.pinRejected(), "Updated user PIN should succeed");
            int joao2Id = srv.listUsers().stream().filter(u -> u.name().equals("joao")).findFirst().orElseThrow().id();
            srv.deleteUser(joao2Id);

            // Subset permission rule: low-privilege manager cannot grant 6144
            CreatedUser low = srv.createUser("lowmgr", SimutPermissions.DASHBOARD | SimutPermissions.USER_MGR, null);
            SimutConfig lowCfg = new SimutConfig(baseUri, "lowmgr", low.temporaryPassword(),
                Duration.ofSeconds(5), 2, Duration.ofMillis(100), Duration.ofSeconds(5));
            try (SimutClient lowClient = new SimutClient(lowCfg)) {
                lowClient.login();
                lowClient.changeForcedPassword("LowPass123");
                boolean rejected = false;
                try {
                    lowClient.createUser("illegal", SimutPermissions.PANEL_OPERATOR, null);
                } catch (SimutRejectedException ex) {
                    rejected = ex.getRejectedFields().contains("users.perms");
                }
                assertTrue(rejected, "Granting perms outside caller mask must throw SimutRejectedException");
            }

            // Non-destructive updateUserPermissions: dry-run rejects perms outside caller mask without deleting user
            srv.createUser("keepme", SimutPermissions.PANEL_OPERATOR, null);
            int keepmeId = srv.listUsers().stream().filter(u -> u.name().equals("keepme")).findFirst().orElseThrow().id();
            boolean updateRejected = false;
            try {
                srv.updateUserPermissions(keepmeId, "keepme",
                    SimutPermissions.PANEL_OPERATOR | SimutPermissions.NET_CONFIG, null);
            } catch (SimutRejectedException ex) {
                updateRejected = ex.getRejectedFields().contains("users.perms");
            }
            assertTrue(updateRejected, "updateUserPermissions with disallowed perms must throw SimutRejectedException");
            boolean stillExists = srv.listUsers().stream().anyMatch(u -> u.name().equals("keepme"));
            assertTrue(stillExists, "updateUserPermissions dry-run rejection must leave user intact");
            srv.deleteUser(keepmeId);

            // Client-side weak password rejection over HTTP must not hit /api/login_chpass or lock out device
            boolean weakRejected = false;
            try {
                srv.changePassword("servidor", "servidor1234", "a");
            } catch (IllegalArgumentException ex) {
                weakRejected = true;
            }
            assertTrue(weakRejected, "Weak password over HTTP must be rejected client-side");
            assertTrue("SIMU000000000001".equals(srv.getStatus().uid()), "Device must not be locked out after client-side rejection");
        }
    }

    private static void testSensors403AutoReloginAndUserMgrOnly(URI baseUri) throws Exception {
        resetSim(baseUri);
        SimutConfig srvCfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));

        try (SimutClient c1 = new SimutClient(srvCfg);
             SimutClient c2 = new SimutClient(srvCfg)) {
            c1.login();
            // c2 logs in with same account, revoking c1's token on the device
            c2.login();
            // /api/sensors returns 403 even when session is gone; SDK checks /api/perms and relogins
            List<SimutSensor> sensors = c1.listSensors();
            assertTrue(sensors.size() == 16, "Auto-relogin on /api/sensors 403 must succeed");

            // USER_MGR-only account (without PERM_SYS_CONFIG) can still create users with PIN
            CreatedUser onlyMgr = c1.createUser("onlymgr", SimutPermissions.USER_MGR, null);
            SimutConfig mgrCfg = new SimutConfig(baseUri, "onlymgr", onlyMgr.temporaryPassword(),
                Duration.ofSeconds(5), 2, Duration.ofMillis(100), Duration.ofSeconds(5));
            try (SimutClient mgrClient = new SimutClient(mgrCfg)) {
                mgrClient.login();
                mgrClient.changeForcedPassword("MgrPass123");
                CreatedUser op = mgrClient.createUser("panelop", 0, "556677");
                assertTrue(!op.pinRejected(), "USER_MGR-only account must create user with PIN");
                int opId = mgrClient.listUsers().stream().filter(u -> u.name().equals("panelop")).findFirst().orElseThrow().id();
                mgrClient.setUserPin(opId, "778899");
            }
        }

        // Admin first PIN change triggers reboot_for: ["web"] and recovers cleanly
        SimutConfig adminCfg = new SimutConfig(baseUri, "admin", "admin1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));
        try (SimutClient admin = new SimutClient(adminCfg)) {
            admin.login();
            CommitResult res = admin.setUserPin(0, "998877", true);
            assertTrue(res.reboot(), "Admin first PIN change must trigger reboot");
            assertTrue(res.rebootFor().contains("web"), "Admin first PIN reboot_for must contain web");
            assertTrue(admin.getStatus().uid().equals("SIMU000000000001"), "Admin client must work after reboot");
        }
    }

    private static void testSensorsAlarmsBusyRetryAndReboot(URI baseUri) throws Exception {
        resetSim(baseUri);
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));

        try (SimutClient client = new SimutClient(cfg)) {
            client.login();

            List<SimutSensor> sensors = client.listSensors();
            assertTrue(sensors.size() == 16, "Expected 16 slots");
            assertTrue(sensors.get(0).active() && sensors.get(0).hwId().equals("STM0001"), "Slot 0 mismatch");

            List<ScanFoundSensor> found = client.scanSensors(Duration.ofSeconds(5));
            assertTrue(found.size() == 3, "Expected 3 scanned sensors");

            // Update alarm limits & maintenance live (no reboot)
            CommitResult almRes = client.updateAlarms(List.of(
                AlarmLimitsUpdate.forSlot(0).temp(1.0, 9.0).active(true).maintSeconds(600).build()
            ));
            assertTrue(!almRes.reboot(), "Alarm update must apply live without reboot");

            List<SimutSensor> afterAlm = client.listSensors();
            assertTrue(afterAlm.get(0).maintRemainingSec() > 0, "Maintenance window should be active");
            client.setMaintenance(0, 0);
            client.setAlarmEnabled(0, false);

            // Simulate 503 Display in use for 1 second -> SDK retries transparently
            postSim(baseUri, "/_sim/touch?sec=1", "");
            CommitResult afterTouch = client.setAlarmEnabled(0, true);
            assertTrue(!afterTouch.reboot(), "Retry after 503 should succeed");

            // Live rename on paired DS18B20 (slot 0) via /api/calib (no reboot, persists across reboots)
            client.renameSensorsLive(Map.of(0, "Câmara DS18B20"));
            assertTrue(client.listSensors().get(0).name().equals("Câmara DS18B20"), "Live DS18B20 rename failed");

            // Rename non-ROM sensor (slot 1 DHT22) via slots -> triggers reboot, waits for online, re-auths
            String oldCfg = client.getStatus().cfgCrc();
            CommitResult ren = client.renameSensors(Map.of(1, "Ambiente Novo"), true);
            assertTrue(ren.reboot(), "Renaming sensor must trigger reboot");
            assertTrue(ren.rebootFor().contains("slots"), "reboot_for must contain slots");

            DeviceStatus statusAfter = client.getStatus();
            assertTrue(!statusAfter.cfgCrc().equals(oldCfg), "cfgCrc must change after rename");
            assertTrue(statusAfter.sensors().get(0).name().equals("Câmara DS18B20"), "DS18B20 live rename must survive reboot");
            assertTrue(statusAfter.sensors().get(1).name().equals("Ambiente Novo"), "Renamed DHT22 not reflected");
            assertTrue(statusAfter.sensors().get(1).hwId().equals("STH0001"), "hwId must remain unchanged");
        }
    }

    private static void testAlarmLimitsFromArithmeticReachTheDevice(URI baseUri) throws Exception {
        // Double.toString wrote 0.1 + 0.2 as 0.30000000000000004 and 0.0005 as 5.0E-4. The device reads a limit by its token
        // (parseFloatStrict: digits and a dot, at most 15 digits) and answered 400 "Alarm limit is not a number"; the
        // simulator reads it the same way. The device keeps a float: that float is what must arrive.
        resetSim(baseUri);
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));
        try (SimutClient client = new SimutClient(cfg)) {
            client.login();
            double lo = 0.1 + 0.2;
            double hi = 190.0 / 9.0;
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0).temp(lo, hi).hum(0.0005, 50.0).build()));
            Map<String, ChannelLimit> limits = client.listSensors().get(0).limits();
            ChannelLimit temp = limits.get("temp");
            ChannelLimit hum = limits.get("hum");
            assertTrue((float) temp.min().doubleValue() == (float) lo && (float) temp.max().doubleValue() == (float) hi,
                "temp limits: " + temp);
            assertTrue((float) hum.min().doubleValue() == 0.0005f && hum.max() == 50.0, "hum limits: " + hum);
        }
    }

    private static void testForcedPasswordChangeAfterTheSessionWasTaken(URI baseUri) throws Exception {
        // One session per account: the login of a second client takes the first one's. The first one's change of the temporary
        // password then answered 403 (no valid session) every time, with the dead token kept; it must log in again and go on.
        resetSim(baseUri);
        SimutConfig srvCfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));
        try (SimutClient srv = new SimutClient(srvCfg)) {
            CreatedUser ana = srv.createUser("ana", SimutPermissions.PANEL_OPERATOR, null);
            SimutConfig anaCfg = new SimutConfig(baseUri, "ana", ana.temporaryPassword(),
                Duration.ofSeconds(5), 2, Duration.ofMillis(100), Duration.ofSeconds(5));
            try (SimutClient a = new SimutClient(anaCfg); SimutClient b = new SimutClient(anaCfg)) {
                assertTrue(!a.login(), "Login of A with the temporary password must redirect to /force_chpass");
                assertTrue(!b.login(), "Login of B (same account) must redirect to /force_chpass too, and takes the session of A");
                a.changeForcedPassword("NovaSenha42");
            }
            SimutConfig changedCfg = new SimutConfig(baseUri, "ana", "NovaSenha42",
                Duration.ofSeconds(5), 2, Duration.ofMillis(100), Duration.ofSeconds(5));
            try (SimutClient again = new SimutClient(changedCfg)) {
                assertTrue(again.login(), "The new password must be the account's, with no change pending");
            }
        }
    }

    private static void testSlotWithoutAnActiveSensorIsIgnoredWithA200(URI baseUri) throws Exception {
        // A slot inside 0..15 with no active sensor is not refused by the SDK and not rejected by the device: the alarms section of
        // commit_all (WebManager_Commit.cpp) and /api/calib (WebManager_Calib.cpp) skip it and answer 200. The simulator
        // does the same; this pins it, so that what the Javadoc and the manual say ("check with listSensors()") stays true.
        resetSim(baseUri);
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));
        try (SimutClient client = new SimutClient(cfg)) {
            List<SimutSensor> before = client.listSensors();
            assertTrue(before.get(0).active() && !before.get(5).active(), "control: slot 0 holds a sensor and slot 5 does not");

            // slot 5 in the same batch as slot 0, which is applied (positive control: the call does work)
            CommitResult batch = client.updateAlarms(List.of(
                AlarmLimitsUpdate.forSlot(5).temp(1.0, 9.0).active(true).maintSeconds(600).build(),
                AlarmLimitsUpdate.forSlot(0).temp(3.0, 7.0).build()));
            assertTrue(batch.rejected().isEmpty(), "an inactive slot must not be reported as rejected: " + batch);
            CommitResult maint = client.setMaintenance(5, 600);
            CommitResult enabled = client.setAlarmEnabled(5, true);
            assertTrue(maint.rejected().isEmpty() && enabled.rejected().isEmpty() && !maint.reboot() && !enabled.reboot(),
                "setMaintenance and setAlarmEnabled on an inactive slot must answer 200 with nothing rejected: " + maint + " / " + enabled);
            // one /api/calib request (the board takes one every 5 s per IP), with slot 0 renamed beside the inactive slot 5
            client.renameSensorsLive(Map.of(5, "Fantasma", 0, "Camara Nova"));

            List<SimutSensor> after = client.listSensors();
            assertTrue(after.get(5).equals(before.get(5)),
                "nothing may change on an inactive slot: before " + before.get(5) + ", after " + after.get(5));
            assertTrue(new ChannelLimit(3.0, 7.0).equals(after.get(0).limits().get("temp")) && "Camara Nova".equals(after.get(0).name()),
                "control: the same calls do apply to the active slot 0, got " + after.get(0));
        }
    }

    private static void testRegistryAndConfigEqualization(URI baseUri) throws Exception {
        resetSim(baseUri);
        String uid = "SIMU000000000001";
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));

        try (SimutClientRegistry registry = new SimutClientRegistry()) {
            SimutClient client = registry.register(uid, cfg);
            assertTrue(client.httpClient() == registry.getHttpClient(),
                "Registered client must share registry HttpClient");
            DeviceStatus initial = client.getStatus();
            String lastCrc = initial.cfgCrc();

            // No CRC change -> returns false without fetching
            assertTrue(!registry.syncIfConfigChangedAsync(uid, lastCrc, lastCrc, snap -> {}).get(),
                "Matching CRC should skip sync");

            // Simulate operator changing limit on the physical display -> CRC changes
            String editBody = "{\"slot\":0,\"temp\":[2.5,7.5],\"user\":\"pjoao\"}";
            String editResp = postSim(baseUri, "/_sim/panel_edit", editBody);
            String newCrc = String.valueOf(SimutJson.parseObject(editResp).get("cfg"));

            // Fire 5 concurrent sync calls while the first callback holds a latch -> must deduplicate to 1 fetch
            AtomicReference<DeviceSnapshot> updated = new AtomicReference<>();
            AtomicInteger syncCalls = new AtomicInteger(0);
            CountDownLatch callbackEntered = new CountDownLatch(1);
            CountDownLatch allowFinish = new CountDownLatch(1);

            List<CompletableFuture<Boolean>> concurrentFutures = new java.util.ArrayList<>(5);
            for (int i = 0; i < 5; i++) {
                concurrentFutures.add(registry.syncIfConfigChangedAsync(uid, newCrc, lastCrc, snap -> {
                    syncCalls.incrementAndGet();
                    updated.set(snap);
                    callbackEntered.countDown();
                    try {
                        allowFinish.await(5, TimeUnit.SECONDS);
                    } catch (InterruptedException ie) {
                        Thread.currentThread().interrupt();
                    }
                }));
                if (i == 0) {
                    assertTrue(callbackEntered.await(5, TimeUnit.SECONDS),
                        "First sync callback must start before launching concurrent callers");
                }
            }
            CompletableFuture<Boolean> firstFuture = concurrentFutures.get(0);
            for (CompletableFuture<Boolean> f : concurrentFutures) {
                assertTrue(f == firstFuture, "In-flight sync calls must share the same CompletableFuture");
            }
            allowFinish.countDown();
            for (CompletableFuture<Boolean> f : concurrentFutures) {
                assertTrue(f.get(), "Deduplicated sync futures must resolve to true");
            }
            assertTrue(syncCalls.get() == 1, "Expected 1 deduplicated snapshot fetch, got: " + syncCalls.get());
            assertTrue(updated.get() != null, "Snapshot callback must fire");
            assertTrue(updated.get().sensors().get(0).limits().get("temp").min() == 2.5,
                "Equalized snapshot must reflect display limit change");

            // After completion, a new mismatching CRC check must run cleanly again (inFlightSyncs cleaned up)
            boolean secondSynced = registry.syncIfConfigChangedAsync(uid, newCrc, lastCrc, snap -> syncCalls.incrementAndGet()).get();
            assertTrue(secondSynced && syncCalls.get() == 2, "Subsequent sync after completion must run");

            // Cooldown suppresses rapid re-syncs from webhook amplification
            registry.setSyncCooldown(Duration.ofSeconds(10));
            boolean throttled = registry.syncIfConfigChangedAsync(uid, newCrc, lastCrc, snap -> syncCalls.incrementAndGet()).get();
            assertTrue(!throttled && syncCalls.get() == 2, "Sync within cooldown must return false without fetching");

            // Disabling cooldown allows immediate sync again
            registry.setSyncCooldown(Duration.ZERO);
            boolean afterCooldownReset = registry.syncIfConfigChangedAsync(uid, newCrc, lastCrc, snap -> syncCalls.incrementAndGet()).get();
            assertTrue(afterCooldownReset && syncCalls.get() == 3, "Sync after clearing cooldown must run");
        }

        // Verify registry.close() logged out cleanly (0 active sessions)
        HttpResponse<String> state = RAW_HTTP.send(
            HttpRequest.newBuilder(baseUri.resolve("/_sim/state")).GET().build(),
            HttpResponse.BodyHandlers.ofString()
        );
        long sessions = ((Number) SimutJson.parseObject(state.body()).get("sessions")).longValue();
        assertTrue(sessions == 0, "Registry close() must log out all sessions, found: " + sessions);
    }

    private static void testRegistryCompletionOrderAndClientReplacement(URI baseUri) throws Exception {
        resetSim(baseUri);
        String uid = "SIMU000000000001";
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));

        // 1. A sync requested from a completion callback must be a NEW sync. whenComplete attached before completion
        //    runs inside complete() on the worker thread; the in-flight entry used to be removed only after that, so
        //    the callback got the finished future back and the second CRC change was never fetched.
        try (SimutClientRegistry registry = new SimutClientRegistry()) {
            registry.register(uid, cfg);
            AtomicInteger fetches = new AtomicInteger();
            CountDownLatch gate = new CountDownLatch(1);
            CompletableFuture<Boolean> first = registry.syncIfConfigChangedAsync(uid, "AAAA0001", "OLD00000", snap -> {
                fetches.incrementAndGet();
                try {
                    gate.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                }
            });
            AtomicReference<CompletableFuture<Boolean>> chained = new AtomicReference<>();
            CountDownLatch chainedSet = new CountDownLatch(1);
            first.whenComplete((ok, err) -> {
                chained.set(registry.syncIfConfigChangedAsync(uid, "AAAA0002", "AAAA0001", snap -> fetches.incrementAndGet()));
                chainedSet.countDown();
            });
            gate.countDown();
            assertTrue(first.get(5, TimeUnit.SECONDS), "First sync must succeed");
            assertTrue(chainedSet.await(5, TimeUnit.SECONDS), "Completion callback must run");
            CompletableFuture<Boolean> second = chained.get();
            assertTrue(second != first, "A sync requested from a completion callback must not get the finished future back");
            assertTrue(second.get(5, TimeUnit.SECONDS) && fetches.get() == 2,
                "The chained sync must fetch again, fetches=" + fetches.get());
        }

        // 2. Replacing a client while its sync is in flight: the old task's cooldown stamp must not throttle the
        //    first sync of the new client (it used to be written after completion, for whatever client was there).
        try (SimutClientRegistry registry = new SimutClientRegistry()) {
            registry.setSyncCooldown(Duration.ofSeconds(30));
            registry.register(uid, cfg);
            CountDownLatch inCallback = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> old = registry.syncIfConfigChangedAsync(uid, "BBBB0001", "OLD00000", snap -> {
                inCallback.countDown();
                try {
                    release.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                }
            });
            assertTrue(inCallback.await(5, TimeUnit.SECONDS), "Old client's sync must be in flight");
            registry.register(uid, cfg);
            release.countDown();
            old.get(5, TimeUnit.SECONDS);
            Thread.sleep(200); // lets a late stamp (the old ordering) land before the next call
            boolean fresh = registry.syncIfConfigChangedAsync(uid, "BBBB0002", "BBBB0001", snap -> { }).get(5, TimeUnit.SECONDS);
            assertTrue(fresh, "The new client's first sync must not be throttled by the replaced client's stamp");
        }

        // 3. A finished sync stamps the cooldown; replacing the client (register) or removing and registering it
        //    again must clear that stamp, or the new client's first sync is throttled for the whole window.
        try (SimutClientRegistry registry = new SimutClientRegistry()) {
            registry.setSyncCooldown(Duration.ofSeconds(30));
            registry.register(uid, cfg);
            assertTrue(registry.syncIfConfigChangedAsync(uid, "CCCC0001", "OLD00000", snap -> { }).get(5, TimeUnit.SECONDS),
                "First sync must run");
            assertTrue(!registry.syncIfConfigChangedAsync(uid, "CCCC0002", "CCCC0001", snap -> { }).get(5, TimeUnit.SECONDS),
                "Control: a second sync inside the cooldown is suppressed");
            registry.register(uid, cfg);
            assertTrue(registry.syncIfConfigChangedAsync(uid, "CCCC0003", "CCCC0001", snap -> { }).get(5, TimeUnit.SECONDS),
                "register() replacing the client must clear the cooldown stamp");
            registry.remove(uid);
            registry.register(uid, cfg);
            assertTrue(registry.syncIfConfigChangedAsync(uid, "CCCC0004", "CCCC0003", snap -> { }).get(5, TimeUnit.SECONDS),
                "remove() must clear the cooldown stamp");
        }

        // 4. Replacing the client while its sync is in flight: a new request must start a sync with the NEW client
        //    instead of sharing the old client's future.
        try (SimutClientRegistry registry = new SimutClientRegistry()) {
            registry.register(uid, cfg);
            CountDownLatch inCallback = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> oldSync = registry.syncIfConfigChangedAsync(uid, "DDDD0001", "OLD00000", snap -> {
                inCallback.countDown();
                try {
                    release.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                }
            });
            assertTrue(inCallback.await(5, TimeUnit.SECONDS), "Old client's sync must be in flight");
            registry.register(uid, cfg);
            CompletableFuture<Boolean> newSync = registry.syncIfConfigChangedAsync(uid, "DDDD0002", "DDDD0001", snap -> { });
            assertTrue(newSync != oldSync, "After register() a sync request must not share the replaced client's future");
            assertTrue(newSync.get(5, TimeUnit.SECONDS), "The new client's sync must run");
            release.countDown();
            oldSync.get(5, TimeUnit.SECONDS);
        }
    }

    private static void testNtpNotSyncedAndDryRunSession(URI baseUri) throws Exception {
        resetSim(baseUri);
        SimutConfig cfg = new SimutConfig(baseUri, "servidor", "servidor1234",
            Duration.ofSeconds(5), 3, Duration.ofMillis(100), Duration.ofSeconds(5));
        try (SimutClient client = new SimutClient(cfg)) {
            // 503 "NTP not synced" (no Retry-After) is lasting: no retry while holding the lock, not "busy"
            postSim(baseUri, "/_sim/ntp?synced=0", "");
            long t0 = System.nanoTime();
            SimutException thrown = null;
            try {
                client.renameSensorsLive(Map.of(0, "Camara Fria"));
            } catch (SimutException ex) {
                thrown = ex;
            }
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(thrown instanceof SimutException.SimutApiException && thrown.getStatusCode() == 503,
                "renameSensorsLive without NTP must raise SimutApiException(503), got " + thrown);
            assertTrue(ms < 3000, "503 without Retry-After must fail fast, took " + ms + " ms");
            postSim(baseUri, "/_sim/ntp?synced=1", "");

            // A dry run of a reboot-class change (sys.name -> "identity") answers reboot:true but the device stays
            // up: no new login. (Firmware and simulator accept only sys, net, alarms and users in a dry run.)
            long before = simLogins(baseUri);
            CommitResult dry = client.commitAll("{\"sys\":{\"name\":\"Ensaio\"}}", true, false, false);
            assertTrue("dry".equals(dry.status()) && dry.reboot(), "Simulator dry run must report reboot:true, got " + dry);
            client.listUsers();
            assertTrue(simLogins(baseUri) == before,
                "A dry run must not force a relogin (logins " + before + " -> " + simLogins(baseUri) + ")");
        }
    }

    private static long simLogins(URI baseUri) throws Exception {
        HttpResponse<String> state = RAW_HTTP.send(
            HttpRequest.newBuilder(baseUri.resolve("/_sim/state")).GET().build(), HttpResponse.BodyHandlers.ofString());
        return ((Number) SimutJson.parseObject(state.body()).get("logins")).longValue();
    }

    private static void resetSim(URI baseUri) throws Exception {
        postSim(baseUri, "/_sim/reset", "");
    }

    private static String postSim(URI baseUri, String path, String jsonBody) throws Exception {
        HttpRequest req = HttpRequest.newBuilder(baseUri.resolve(path))
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(jsonBody))
            .build();
        HttpResponse<String> resp = RAW_HTTP.send(req, HttpResponse.BodyHandlers.ofString());
        if (resp.statusCode() != 200) {
            throw new IllegalStateException("Sim control failed HTTP " + resp.statusCode() + ": " + resp.body());
        }
        return resp.body();
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
