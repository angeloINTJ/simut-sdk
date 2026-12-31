package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CommitResult.IssuedCredential;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.ScanFoundSensor;
import io.github.angelointj.simut.model.SensorDetail;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.TerminalSnapshot;
import io.github.angelointj.simut.model.SimutUser;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.net.URLDecoder;
import java.net.http.HttpClient;
import java.net.http.HttpHeaders;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedDeque;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

/**
 * Client behaviour against a scripted fake device (JDK {@link HttpServer}): the answers that are hard to obtain
 * from the simulator on demand (503 without Retry-After, {@code reboot:true} in a dry run) and the requests the
 * client must NOT send. Every case here failed on the code before its fix (see CHANGELOG), except the ones whose comment
 * names a mutant: a review changed the client by hand and every suite still passed, so those pass on the code as it is
 * and fail on that change.
 */
public final class SimutClientBehaviorTest {

    public static void main(String[] args) throws Exception {
        testUserNamesTheFirmwareCannotParseAreRefusedBeforeAnyRequest();
        testSetUserPermissionsSendsOnePermActionAndNothingElse();
        testSetUserPermissionsRefusalsAreThrownAndUsersTypeNamesTheFirmware();
        testNewPasswordOfDigestLengthIsRefusedBeforeAnyRequest();
        testMaintOutsideFirmwareRangeIsRefusedBeforeAnyRequest();
        testDryRunWithRebootKeepsTheSession();
        testPersistent503IsNotRetriedAndNotReportedAsBusy();
        testTransient503IsRetriedAndReportedAsBusy();
        testBusyRetryOfTheFormPathWaitsForTheRetryAfterOfTheDevice();
        testBusyRetryOfTheJsonPathWaitsForTheRetryAfterOfTheDevice();
        testExpiredSessionOnTheFormPathIsRenewedOnceAndTheRequestResent();
        testExpiredSessionOnTheJsonPathIsRenewedOnceAndTheRequestResent();
        testClosedClientNeverLogsInAgain();
        testHugeTimeoutsDoNotOverflow();
        testConfigRejectsNonPositiveDurations();
        testPostOnAConnectionTheDeviceJustClosedIsResentOnce();
        testAnswerCutAfterItsFirstByteIsNeverResent();
        testMalformedAnswersFailInsteadOfBlankData();
        testDiagnosticResponses();
        testRetrySleepIsCapped();
        testPinWithoutReadablePolicyIsCheckedBeforeAnyCommit();
        testSensorNamesTheFirmwareWouldChangeAreRefused();
        testNumbersOutOfRangeOrFractionalAreMalformed();
        testWaitForOnlineSleepsAreBoundedByTheDeadline();
        testWaitForOnlineProbesAtLeastOnce();
        testForcedPasswordChangeRecoversFromALostSession();
        testForcedPasswordChangeWithNothingPendingReloginsOnceAndFails();
        testForcedPasswordChangeOnASessionItOpenedDoesNotLogInTwice();
        testAlarmSlotOutOfRangeIsRefusedBeforeAnyRequest();
        testAlarmLimitNullKeepsTheBoundOnTheWire();
        testAlarmLimitsGoOutInTheFormTheFirmwareReads();
        testAlarmLuxTakesAChannelLimitLikeTheOtherChannels();
        testCloseWakesTheBusyRetryOfTheFormPath();
        testCloseWakesTheBusyRetryOfTheJsonPath();
        testCloseEndsWaitForOnline();
        testCloseEndsScanSensors();
        testConcurrentScansAreSerialized();
        testScanGivesUpAtItsOwnTimeoutWhileWaitingForAnotherScan();
        testScanTimeoutCountsTheWaitForAnotherScan();
        testScanWaitEndsWhenTheCallerIsInterrupted();
        testScanWithAnEnormousTimeoutStillWaitsForItsTurn();
        testScanSensorsWithANonPositiveTimeoutIsRefusedBeforeAnyRequest();
        testScanSensorsPollsAtLeastOnceWhateverItsTimeout();
        testCrcThatDiffersOnlyInCaseIsTheCrcAlreadyKnown();
        testNewerCrcDuringASyncQueuesOneFollowUp();
        testFollowUpCrcThatDiffersOnlyInCaseJoinsTheFollowUp();
        testFollowUpIsNotHeldBackByTheCooldown();
        testQueuedFollowUpFailsWhenTheClientIsDropped();
        testFollowUpThatRunsIsTheCollectionInFlight();
        testRefusedTaskFailsItsFutureAndLeavesNothingInFlight();
        testResetUserPasswordOnOwnAccountAdoptsNewPassword();
        testUpdateUserPermissionsOnOwnAccountAdoptsNewPassword();
        testCommitAllSectionNamesAreRefusedInUserAndSensorNames();
        testCommitAllPayloadLimitAndFlags();
        testChangePasswordAdoptsOnlyExactUsernameMatch();
        testRenameSensorsLiveRetriesOn429();
        testUpdateUserPermissionsDryRunToleratesUsersPin();
        testClearUserPinAndUpdateAlarmsThrowOnRejected();
        testLoginRejectsMissingCookieAndLockedLoginInit();
        testBusyRetriesRespectExactMaxBusyRetries();
        testSensorDetailMcuTempAndTelSyncLowRssi();
        testDefaultCalibrationGuards();
        System.out.println("ALL JAVA CLIENT BEHAVIOUR TESTS PASSED.");
    }

    /** The bodies the simulator gives to a 401 and to a busy 503. */
    private static final String UNAUTHORIZED = "{\"error\":\"Unauthorized\"}";
    private static final String DISPLAY_IN_USE = "{\"error\":\"Display in use. Retry shortly.\"}";

    /** Minimal scripted device: login flow, logout, and per-path canned answers with request counters. */
    private static final class FakeDevice implements AutoCloseable {
        final HttpServer server;
        final AtomicInteger logins = new AtomicInteger();
        final AtomicInteger logouts = new AtomicInteger();
        final AtomicInteger commits = new AtomicInteger();
        final AtomicInteger calibs = new AtomicInteger();
        final AtomicInteger loginInits = new AtomicInteger();
        final AtomicInteger telSyncCalls = new AtomicInteger();
        final AtomicInteger scanStarts = new AtomicInteger();
        final AtomicInteger scanBusyAnswers = new AtomicInteger();
        final AtomicInteger scanResultReads = new AtomicInteger();
        /** How long a scan takes. The scanner below is SensorManager's: IDLE, SCANNING, COMPLETE. */
        volatile long scanMs = 300;
        private int scanState;
        private long scanDoneAtNanos;
        final AtomicInteger forcedChanges = new AtomicInteger();
        /** The one session /api/force_chpass honours: the last one issued, since an account holds a single session (allocSessionSlot reuses its slot). */
        volatile String currentToken = "";
        /** Where /api/login sends the account: "/force_chpass" while a password change is pending. */
        volatile String loginRedirect = "/";
        /** A change is pending: /api/force_chpass accepts it, once. Without one, or without a live session, it answers 403 (WebManager_Auth.cpp). */
        volatile boolean changePending;
        /** The pass field of the last /api/login, and the p1 of the change the device accepted. */
        volatile String lastLoginPass = "";
        volatile String acceptedPassword = "";
        volatile String commitBody = "{\"status\":\"ok\",\"reboot\":false,\"applied\":[]}";
        volatile int commitStatus = 200;
        volatile String commitRetryAfter;
        volatile int calibStatus = 200;
        volatile String calibRetryAfter;
        /** 403 is an account with PERM_USER_MGR but without PERM_SYS_CONFIG: it cannot read the PIN policy. */
        volatile int configStatus = 200;
        /** Anything but 200 is a device that is still rebooting. */
        volatile int loginInitStatus = 200;
        /** The _payload of the last commit_all. */
        volatile String lastPayload = "";
        /** Every field of the last commit_all, _dry, _nosave and _reboot included. */
        volatile Map<String, String> lastCommitForm = Map.of();
        /** The cfg CRC /api/status reports while statusBody is null. */
        volatile String cfgCrc = "0A1B2C3D";
        volatile String statusBody;
        final AtomicInteger statusReads = new AtomicInteger();
        volatile String usersBody = "[{\"id\":1,\"name\":\"server\",\"perms\":7945}]";
        volatile String sensorsBody = "{\"types\":[],\"slots\":[]}";
        volatile String alarmsBody = "{\"sensors\":[]}";
        /** Answers queued for a path (see {@link #script}): served one per request, in order, before the path's normal answer. */
        private final Map<String, Deque<Scripted>> scripts = new ConcurrentHashMap<>();
        /** What /api/status, /api/commit_all and /api/calib received, answered from a script or not, in arrival order. */
        private final List<Received> arrivals = Collections.synchronizedList(new ArrayList<>());
        /** Accounts (id to name) as users.actions leaves them. */
        final Map<Integer, String> accounts = Collections.synchronizedMap(new TreeMap<>(Map.of(1, "server", 3, "ana")));
        private int nextAccountId = 4;

        FakeDevice() throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/api/login_init", ex -> {
                loginInits.incrementAndGet();
                if (answeredByScript(ex, "")) {
                    return;
                }
                send(ex, loginInitStatus,
                    loginInitStatus == 200 ? "{\"nonce\":\"n0\",\"locked\":false}" : "{\"error\":\"rebooting\"}", null);
            });
            server.createContext("/api/login", ex -> {
                int n = logins.incrementAndGet();
                lastLoginPass = readForm(ex).getOrDefault("pass", "");
                if (answeredByScript(ex, "")) {
                    return;
                }
                currentToken = "tok" + n;
                ex.getResponseHeaders().add("Set-Cookie", "SIMUTSESS=tok" + n + "; Path=/; HttpOnly");
                send(ex, 200, "{\"ok\":true,\"redirect\":\"" + loginRedirect + "\"}", null);
            });
            server.createContext("/api/login_chpass", ex -> {
                readForm(ex);
                send(ex, 200, "{\"ok\":true}", null);
            });
            server.createContext("/api/force_chpass", ex -> {
                forcedChanges.incrementAndGet();
                Map<String, String> form = readForm(ex);
                String auth = ex.getRequestHeaders().getFirst("Authorization");
                if (auth == null || !auth.equals("Bearer " + currentToken) || !changePending) {
                    send(ex, 403, "Forbidden", null);
                } else {
                    changePending = false;
                    acceptedPassword = form.getOrDefault("p1", "");
                    send(ex, 200, "{\"status\":\"ok\"}", null);
                }
            });
            server.createContext("/logout", ex -> {
                logouts.incrementAndGet();
                ex.sendResponseHeaders(204, -1);
                ex.close();
            });
            server.createContext("/api/commit_all", ex -> {
                commits.incrementAndGet();
                Map<String, String> form = readForm(ex);
                String payload = form.getOrDefault("_payload", "");
                lastPayload = payload;
                lastCommitForm = form;
                if (answeredByScript(ex, payload)) {
                    return;
                }
                if (payload.contains("\"actions\"")) {
                    send(ex, 200, applyUsersActions(payload, "1".equals(form.get("_dry"))), null);
                } else {
                    send(ex, commitStatus, commitBody, commitRetryAfter);
                }
            });
            server.createContext("/api/action", ex -> {
                String query = ex.getRequestURI().getQuery();
                if ("op=tel_sync".equals(query)) {
                    telSyncCalls.incrementAndGet();
                    if (answeredByScript(ex, "")) {
                        return;
                    }
                    send(ex, 200, "{\"ok\":true}", null);
                } else if ("op=sensor_scan".equals(query)) {
                    scanStart(ex);
                } else if ("op=scan_results".equals(query)) {
                    send(ex, 200, scanResults(), null);
                } else {
                    send(ex, 400, "{\"error\":\"op\"}", null);
                }
            });
            server.createContext("/api/config", ex -> send(ex, configStatus,
                configStatus == 200 ? "{\"pin_min\":4,\"pin_max\":8,\"pin_kb\":3,\"pin_alpha\":0}" : "{\"error\":\"Forbidden\"}", null));
            server.createContext("/api/status", ex -> {
                statusReads.incrementAndGet();
                if (answeredByScript(ex, "")) {
                    return;
                }
                String body = statusBody;
                send(ex, 200, body != null ? body
                    : "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"" + cfgCrc + "\",\"ntp\":1},\"sensors\":[]}", null);
            });
            server.createContext("/api/users", ex -> send(ex, 200, usersBody, null));
            server.createContext("/api/sensors", ex -> send(ex, 200, sensorsBody, null));
            server.createContext("/api/alarms", ex -> send(ex, 200, alarmsBody, null));
            server.createContext("/api/calib", ex -> {
                calibs.incrementAndGet();
                if (answeredByScript(ex, new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8))) {
                    return;
                }
                String body = calibStatus == 200 ? "{\"ok\":true}" : "{\"error\":\"NTP not synced\"}";
                send(ex, calibStatus, body, calibRetryAfter);
            });
            server.start();
        }

        /** SensorManager::startScan: a scan in progress answers busy; an idle or finished scanner starts over. */
        private void scanStart(HttpExchange ex) throws IOException {
            boolean busy;
            synchronized (this) {
                refreshScan();
                busy = scanState == 1;
                if (busy) {
                    scanBusyAnswers.incrementAndGet();
                } else {
                    scanState = 1;
                    scanDoneAtNanos = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(scanMs);
                    scanStarts.incrementAndGet();
                }
            }
            if (busy) {
                send(ex, 200, "{\"busy\":true}", null);
            } else {
                send(ex, 202, "{\"started\":true}", null);
            }
        }

        /**
         * SensorManager::getScanResults: a finished scan goes to the first reader and is forgotten (COMPLETE, then
         * IDLE); everything else, an idle scanner included, answers the progress of a scan in flight.
         */
        private synchronized String scanResults() {
            refreshScan();
            scanResultReads.incrementAndGet();
            if (scanState == 2) {
                scanState = 0;
                return "{\"scanning\":false,\"found\":[{\"pin\":2,\"type\":1,\"rom\":\"28FF641E8016034A\",\"name\":\"DS18B20\"}]}";
            }
            return "{\"scanning\":true,\"step\":1,\"total\":17,\"pin\":1,\"bus\":\"GPIO\",\"found\":0}";
        }

        synchronized boolean scanning() {
            refreshScan();
            return scanState == 1;
        }

        /** Ends the scan in progress now, as if it had run its course: the next read of the results hands it over. */
        synchronized void finishScan() {
            if (scanState == 1) scanDoneAtNanos = System.nanoTime();
        }

        private void refreshScan() {
            if (scanState == 1 && System.nanoTime() >= scanDoneAtNanos) scanState = 2;
        }

        private static Map<String, String> readForm(HttpExchange ex) throws IOException {
            String raw = new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            Map<String, String> form = new HashMap<>();
            for (String part : raw.split("&")) {
                int eq = part.indexOf('=');
                if (eq > 0) {
                    form.put(URLDecoder.decode(part.substring(0, eq), StandardCharsets.UTF_8),
                        URLDecoder.decode(part.substring(eq + 1), StandardCharsets.UTF_8));
                }
            }
            return form;
        }

        /**
         * users.actions the way firmware v3.0.4-pro reads it (WebManager_Commit.cpp): the array ends at the first ']'
         * and each action at the first '}', even inside a string. del and add change {@link #accounts}; a dry run
         * only answers. An add that survives the reader is answered with a credential, as the device does.
         */
        private synchronized String applyUsersActions(String payload, boolean dry) {
            int at = payload.indexOf("\"actions\"");
            int arrStart = payload.indexOf('[', at);
            int arrEnd = arrStart >= 0 ? payload.indexOf(']', arrStart) : -1;
            StringBuilder creds = new StringBuilder();
            if (arrStart >= 0 && arrEnd > arrStart) {
                String arr = payload.substring(arrStart, arrEnd + 1);
                int from = 0;
                while ((from = arr.indexOf('{', from)) >= 0) {
                    int to = arr.indexOf('}', from);
                    if (to < 0) break;
                    String obj = arr.substring(from, to + 1);
                    from = to + 1;
                    String type = textField(obj, "type");
                    if ("del".equals(type) && !dry) {
                        accounts.remove(Integer.parseInt(rawField(obj, "id")));
                    } else if ("add".equals(type)) {
                        String name = textField(obj, "name");
                        if (!dry) accounts.put(nextAccountId++, name);
                        if (creds.length() > 0) creds.append(',');
                        creds.append("{\"u\":\"").append(name).append("\",\"p\":\"TEMP1234\"}");
                    }
                }
            }
            return "{\"status\":\"" + (dry ? "dry" : "ok") + "\",\"reboot\":false,\"applied\":[\"users\"],\"rejected\":[]"
                + (creds.length() > 0 && !dry ? ",\"creds\":[" + creds + "]" : "") + "}";
        }

        private static String textField(String obj, String key) {
            int k = obj.indexOf("\"" + key + "\":\"");
            if (k < 0) return "";
            int s = k + key.length() + 4;
            int e = obj.indexOf('"', s);
            return e < 0 ? "" : obj.substring(s, e);
        }

        private static String rawField(String obj, String key) {
            int k = obj.indexOf("\"" + key + "\":");
            if (k < 0) return "-1";
            int s = k + key.length() + 3;
            int e = s;
            while (e < obj.length() && (Character.isDigit(obj.charAt(e)) || obj.charAt(e) == '-')) e++;
            return obj.substring(s, e);
        }

        private static void send(HttpExchange ex, int status, String body, String retryAfter) throws IOException {
            ex.getRequestBody().readAllBytes();
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().add("Content-Type", "application/json");
            if (retryAfter != null) {
                ex.getResponseHeaders().add("Retry-After", retryAfter);
            }
            ex.sendResponseHeaders(status, bytes.length);
            try (OutputStream os = ex.getResponseBody()) {
                os.write(bytes);
            }
        }

        /**
         * Queues an answer for {@code path}: the next request to reach it, after those queued before, gets it instead of the
         * normal one (a 401 for an expired session, a 503 with Retry-After for a busy display). Only /api/status,
         * /api/commit_all and /api/calib take a script.
         */
        void script(String path, int status, String body, String retryAfter) {
            scripts.computeIfAbsent(path, p -> new ConcurrentLinkedDeque<>()).addLast(new Scripted(status, body, retryAfter));
        }

        /** The requests {@code path} received, in arrival order. */
        List<Received> received(String path) {
            synchronized (arrivals) {
                return arrivals.stream().filter(r -> r.path().equals(path)).toList();
            }
        }

        /** Notes the request and, if an answer is queued for its path, sends it: true when the request has been answered. */
        private boolean answeredByScript(HttpExchange ex, String body) throws IOException {
            String path = ex.getRequestURI().getPath();
            arrivals.add(new Received(path, ex.getRequestHeaders().getFirst("Authorization"), body));
            Deque<Scripted> queue = scripts.get(path);
            Scripted next = queue == null ? null : queue.pollFirst();
            if (next == null) {
                return false;
            }
            send(ex, next.status(), next.body(), next.retryAfter());
            return true;
        }

        private record Scripted(int status, String body, String retryAfter) { }

        /** A request as the device saw it: the path, the Authorization header (null if none) and the body (the _payload of commit_all). */
        record Received(String path, String authorization, String body) { }

        URI baseUri() {
            return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        }

        SimutConfig config(int maxBusyRetries) {
            return new SimutConfig(baseUri(), "server", "Server1234",
                Duration.ofSeconds(5), maxBusyRetries, Duration.ofMillis(50), Duration.ofSeconds(2));
        }

        @Override
        public void close() {
            server.stop(0);
        }
    }

    private static void testUserNamesTheFirmwareCannotParseAreRefusedBeforeAnyRequest() throws Exception {
        // The firmware's users.actions reader ends the array at the first ']' and an action at the first '}', even
        // inside a string: in updateUserPermissions the "add" after the "del" vanished and the account was lost.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            expectIae(() -> client.createUser("a]b", SimutPermissions.PANEL_OPERATOR, null), "createUser with ']'");
            expectIae(() -> client.updateUserPermissions(3, "a]b", SimutPermissions.PANEL_OPERATOR, null),
                "updateUserPermissions with ']'");
            expectIae(() -> client.updateUserPermissions(3, "a}b", SimutPermissions.PANEL_OPERATOR, null),
                "updateUserPermissions with '}'");
            assertTrue(dev.commits.get() == 0, "a refused name must not reach /api/commit_all, got " + dev.commits.get());
        }
        // The firmware's own isValidName(name, 15) rules, measured in UTF-8 bytes after trim
        for (String ok : new String[] {"operador", "José", "abcdefghijklmno", " maria ", "maria\n", "\tmaria"}) {
            SimutClient.validateUserName(ok);
        }
        for (String bad : new String[] {"abcdefghijklmnop", "çççççççç", "a\"b", "a\\b", "a\tb", "   ", "",
                "\u0001maria", "ma\uD800ria", "ma\uDC00ria"}) {
            expectIae(() -> SimutClient.validateUserName(bad), "validateUserName(" + bad.replace("\t", "\\t") + ")");
        }
    }

    private static void testSetUserPermissionsSendsOnePermActionAndNothingElse() throws Exception {
        // Firmware v3.1.0-pro: {"type":"perm"} changes the bits and keeps the password and the PIN. One live commit, no dry
        // run, no del and no add: those are updateUserPermissions, which re-creates the account.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 200, "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"]}", null);
            CommitResult res = client.setUserPermissions(5, SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT);
            assertTrue(res.applied().contains("users") && res.rejected().isEmpty(), "perm result: " + res);
            List<FakeDevice.Received> got = dev.received("/api/commit_all");
            assertTrue(got.size() == 1 && dev.commits.get() == 1, "exactly one commit, got " + got.size());
            String expected = "{\"users\":{\"actions\":[{\"type\":\"perm\",\"id\":5,\"perms\":7433}]}}";
            assertTrue(expected.equals(got.get(0).body()), "perm payload: " + got.get(0).body());
            assertTrue(dev.lastCommitForm.keySet().equals(java.util.Set.of("_payload")),
                "a live commit, without _dry, _nosave or _reboot: " + dev.lastCommitForm.keySet());
        }
    }

    private static void testSetUserPermissionsRefusalsAreThrownAndUsersTypeNamesTheFirmware() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            // A refusal of the bits (users.perms) or of the account (users.id) comes back with HTTP 200, as every refusal
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[],\"rejected\":[\"users.perms\"]}", null);
            try {
                client.setUserPermissions(5, SimutPermissions.ALL_BITS);
                throw new AssertionError("users.perms must be thrown");
            } catch (SimutRejectedException ex) {
                assertTrue(ex.getRejectedFields().equals(List.of("users.perms")), "rejected: " + ex.getRejectedFields());
                assertTrue(!ex.getMessage().contains("v3.1.0-pro"), "users.perms is not an old firmware: " + ex.getMessage());
            }
            // Firmware v3.0.4-pro has no perm action and answers users.type: the message says what that means
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[],\"rejected\":[\"users.type\"]}", null);
            try {
                client.setUserPermissions(5, SimutPermissions.PANEL_OPERATOR);
                throw new AssertionError("users.type must be thrown");
            } catch (SimutRejectedException ex) {
                assertTrue(ex.getRejectedFields().equals(List.of("users.type")), "rejected: " + ex.getRejectedFields());
                assertTrue(ex.getMessage().endsWith(" (the firmware has no perm action: it is older than v3.1.0-pro; there,"
                    + " updateUserPermissions re-creates the account)"), "users.type must name the firmware and the way out: "
                    + ex.getMessage());
            }
        }
    }

    private static void testNewPasswordOfDigestLengthIsRefusedBeforeAnyRequest() throws Exception {
        // A field of 64 characters is a SHA-256 to the device's login page, and a current password of 64 UTF-8 bytes is one
        // to /api/login_chpass over HTTPS on firmware v3.1.0-pro: neither is set, and nothing reaches the device.
        String sixtyFour = "a".repeat(63) + "1";
        String sixtyFourBytes = "a".repeat(61) + "é" + "1";
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            expectIae(() -> client.changeForcedPassword(sixtyFour), "changeForcedPassword with 64 characters");
            expectIae(() -> client.changeForcedPassword(sixtyFourBytes), "changeForcedPassword with 64 UTF-8 bytes");
            expectIae(() -> client.changePassword("server", "Server1234", sixtyFour), "changePassword with 64 characters");
            assertTrue(dev.logins.get() == 0 && dev.loginInits.get() == 0 && dev.forcedChanges.get() == 0,
                "a refused password must not reach the device: logins " + dev.logins.get() + ", nonces "
                    + dev.loginInits.get() + ", changes " + dev.forcedChanges.get());
        }
    }

    private static void testMaintOutsideFirmwareRangeIsRefusedBeforeAnyRequest() throws Exception {
        // Above MAINT_MAX_SEC the firmware clamps the window to 30 days, APPLIES it and lists "maint" in rejected.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            expectIae(() -> client.setMaintenance(0, SimutClient.MAINT_MAX_SEC + 1), "maint above the cap");
            expectIae(() -> client.setMaintenance(0, -1), "negative maint");
            assertTrue(dev.commits.get() == 0, "a refused maint must not reach /api/commit_all");
            client.setMaintenance(0, SimutClient.MAINT_MAX_SEC);
            assertTrue(dev.commits.get() == 1, "maint equal to the cap must be sent");
        }
    }

    private static void testDryRunWithRebootKeepsTheSession() throws Exception {
        // In a dry run "reboot":true means "a real commit would reboot"; the device stays up, the token stays valid.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.commitBody = "{\"status\":\"dry\",\"reboot\":true,\"applied\":[\"slots\"],\"reboot_for\":[\"slots\"]}";
            client.commitAll("{\"slots\":{}}", true, false, false);
            client.commitAll("{\"slots\":{}}", true, false, false);
            assertTrue(dev.logins.get() == 1, "a dry run must not force a relogin, logins=" + dev.logins.get());
        }
    }

    private static void testPersistent503IsNotRetriedAndNotReportedAsBusy() throws Exception {
        // /api/calib answers 503 "NTP not synced" WITHOUT Retry-After: a lasting condition, not a busy display.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(3))) {
            dev.calibStatus = 503;
            dev.calibRetryAfter = null;
            long t0 = System.nanoTime();
            SimutException thrown = null;
            try {
                client.renameSensorsLive(Map.of(0, "Camara"));
            } catch (SimutException ex) {
                thrown = ex;
            }
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(thrown instanceof SimutApiException && thrown.getStatusCode() == 503,
                "503 without Retry-After must be SimutApiException(503), got " + thrown);
            assertTrue(dev.calibs.get() == 1, "503 without Retry-After must not be retried, requests=" + dev.calibs.get());
            assertTrue(ms < 3000, "503 without Retry-After must fail fast, took " + ms + " ms");
        }
    }

    private static void testTransient503IsRetriedAndReportedAsBusy() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.calibStatus = 503;
            dev.calibRetryAfter = "1";
            SimutException thrown = null;
            try {
                client.renameSensorsLive(Map.of(0, "Camara"));
            } catch (SimutException ex) {
                thrown = ex;
            }
            assertTrue(thrown instanceof SimutBusyException, "503 with Retry-After must end as SimutBusyException, got " + thrown);
            assertTrue(dev.calibs.get() == 2, "503 with Retry-After must be retried maxBusyRetries times, requests=" + dev.calibs.get());
        }
    }

    // The form path and the JSON path (POST /api/calib: renameSensorsLive and enableDefaultCalibration use it, commit_all goes through the form path) each
    // carry their own copy of the busy retry and of the relogin on a 401, so each copy has its own test. Every mutant named below
    // survived all three suites: the retry code was only ever run by closing the client in the middle of it.

    private static void testBusyRetryOfTheFormPathWaitsForTheRetryAfterOfTheDevice() throws Exception {
        // Mutant: the form path sleeps a fixed 3 s (its fallback) whatever the 503 says. This device asks for 1 s: the call must wait
        // that long, neither retrying at once into a busy device nor sleeping 3 s with the device lock held.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.script("/api/commit_all", 503, DISPLAY_IN_USE, "1");
            long t0 = System.nanoTime();
            CommitResult result = null;
            Throwable failure = null;
            try {
                result = client.commitAll("{\"alarms\":{}}", false, false, false);
            } catch (Throwable ex) {
                failure = ex;
            }
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(failure == null && result != null && "ok".equals(result.status()),
                "a 503 with Retry-After followed by a 200 must succeed, got " + (failure != null ? failure : result));
            assertTrue(dev.commits.get() == 2 && dev.logins.get() == 1,
                "the request must be sent once more on the same session: requests=" + dev.commits.get() + ", logins=" + dev.logins.get());
            assertTrue(ms >= 1000 && ms < 3000,
                "the retry must wait for the Retry-After of 1 s, not skip it and not sleep a fixed 3 s: took " + ms + " ms");
        }
    }

    private static void testBusyRetryOfTheJsonPathWaitsForTheRetryAfterOfTheDevice() throws Exception {
        // Mutants: the JSON path, whose retry has its own sleep (fallback 5 s), sleeps a fixed 5 s whatever the 503 says, or does not sleep.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.script("/api/calib", 503, DISPLAY_IN_USE, "1");
            long t0 = System.nanoTime();
            Throwable failure = capture(() -> {
                client.renameSensorsLive(Map.of(0, "Camara"));
                return null;
            });
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(failure == null, "a 503 with Retry-After followed by a 200 must succeed, got " + failure);
            assertTrue(dev.calibs.get() == 2 && dev.logins.get() == 1,
                "the request must be sent once more on the same session: requests=" + dev.calibs.get() + ", logins=" + dev.logins.get());
            assertTrue(ms >= 1000 && ms < 3000,
                "the retry must wait for the Retry-After of 1 s, not skip it and not sleep a fixed 3 s or 5 s: took " + ms + " ms");
        }
    }

    // A 401 on an authenticated request means the session is gone (it ends after 15 min idle, or when the same account logs in
    // elsewhere): the client drops the token, logs in ONCE more and sends the same request with the new token. If that one is refused
    // too, another login would not help (it costs the device a password hash each time): the 401 is thrown.

    private static void testExpiredSessionOnTheFormPathIsRenewedOnceAndTheRequestResent() throws Exception {
        // Mutant: the form path stops taking a 401 for an expired session, so every call after the session ended fails with it.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/status", 401, UNAUTHORIZED, null);
            DeviceStatus status = null;
            Throwable failure = null;
            try {
                status = client.getStatus();
            } catch (Throwable ex) {
                failure = ex;
            }
            assertTrue(failure == null && status != null && "SIMU1".equals(status.uid()),
                "a 401 on a GET must end in a new session and a resend that succeeds, got " + (failure != null ? failure : status));
            assertTrue(dev.loginInits.get() == 2 && dev.logins.get() == 2,
                "the call opens a session and the 401 makes it open one more: login_init=" + dev.loginInits.get() + ", logins=" + dev.logins.get());
            expectResentWithTheNewToken(dev, "/api/status", "", "GET /api/status");
        }
        // A POST: the form goes out again, whole
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 401, UNAUTHORIZED, null);
            CommitResult result = null;
            Throwable failure = null;
            try {
                result = client.commitAll("{\"alarms\":{}}", false, false, false);
            } catch (Throwable ex) {
                failure = ex;
            }
            assertTrue(failure == null && result != null && "ok".equals(result.status()),
                "a 401 on a POST must end in a new session and a resend that succeeds, got " + (failure != null ? failure : result));
            assertTrue(dev.loginInits.get() == 2 && dev.logins.get() == 2,
                "the call opens a session and the 401 makes it open one more: login_init=" + dev.loginInits.get() + ", logins=" + dev.logins.get());
            expectResentWithTheNewToken(dev, "/api/commit_all", "{\"alarms\":{}}", "POST /api/commit_all");
        }
        // A second 401 in a row is thrown after exactly one relogin and one resend: a loop would be served by the third request
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/status", 401, UNAUTHORIZED, null);
            dev.script("/api/status", 401, UNAUTHORIZED, null);
            Throwable t = capture(client::getStatus);
            assertTrue(t instanceof SimutApiException && ((SimutException) t).getStatusCode() == 401,
                "a 401 that a new session does not cure must end as SimutApiException(401), got " + t);
            assertTrue(dev.loginInits.get() == 2 && dev.logins.get() == 2 && dev.statusReads.get() == 2,
                "one relogin and one resend, then the 401: login_init=" + dev.loginInits.get() + ", logins=" + dev.logins.get()
                    + ", requests=" + dev.statusReads.get());
            // control: the session that relogin opened is live, so the next call logs in no more and carries its token
            assertTrue("SIMU1".equals(client.getStatus().uid()) && dev.logins.get() == 2
                    && tokensSeen(dev, "/api/status").equals(List.of("Bearer tok1", "Bearer tok2", "Bearer tok2")),
                "control: the next call must reuse the session of the relogin, logins=" + dev.logins.get()
                    + ", tokens=" + tokensSeen(dev, "/api/status"));
        }
    }

    private static void testExpiredSessionOnTheJsonPathIsRenewedOnceAndTheRequestResent() throws Exception {
        // Mutants: the JSON path stops taking a 401 for an expired session; and it logs in again but does not send the request again,
        // so the call still ends with the 401 it came to cure.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/calib", 401, UNAUTHORIZED, null);
            Throwable failure = capture(() -> {
                client.renameSensorsLive(Map.of(0, "Camara"));
                return null;
            });
            assertTrue(failure == null, "a 401 must end in a new session and a resend that succeeds, got " + failure);
            assertTrue(dev.loginInits.get() == 2 && dev.logins.get() == 2,
                "the call opens a session and the 401 makes it open one more: login_init=" + dev.loginInits.get() + ", logins=" + dev.logins.get());
            expectResentWithTheNewToken(dev, "/api/calib", "Camara", "POST /api/calib");
        }
        // A second 401 in a row is thrown after exactly one relogin and one resend
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/calib", 401, UNAUTHORIZED, null);
            dev.script("/api/calib", 401, UNAUTHORIZED, null);
            Throwable t = capture(() -> {
                client.renameSensorsLive(Map.of(0, "Camara"));
                return null;
            });
            assertTrue(t instanceof SimutApiException && ((SimutException) t).getStatusCode() == 401,
                "a 401 that a new session does not cure must end as SimutApiException(401), got " + t);
            assertTrue(dev.loginInits.get() == 2 && dev.logins.get() == 2 && dev.calibs.get() == 2,
                "one relogin and one resend, then the 401: login_init=" + dev.loginInits.get() + ", logins=" + dev.logins.get()
                    + ", requests=" + dev.calibs.get());
            // control: the session that relogin opened is live, so the next call logs in no more and carries its token
            client.renameSensorsLive(Map.of(0, "Camara"));
            assertTrue(dev.logins.get() == 2 && tokensSeen(dev, "/api/calib").equals(List.of("Bearer tok1", "Bearer tok2", "Bearer tok2")),
                "control: the next call must reuse the session of the relogin, logins=" + dev.logins.get()
                    + ", tokens=" + tokensSeen(dev, "/api/calib"));
        }
    }

    /** The Authorization header of each request {@code path} received, in arrival order. */
    private static List<String> tokensSeen(FakeDevice dev, String path) {
        List<String> tokens = new ArrayList<>();
        for (FakeDevice.Received r : dev.received(path)) {
            tokens.add(r.authorization());
        }
        return tokens;
    }

    /**
     * The device saw the request twice, 401 and resend: the first with the token of the session the call opened, the second with
     * the one the relogin issued, and the same body both times (which must contain {@code mustContain}).
     */
    private static void expectResentWithTheNewToken(FakeDevice dev, String path, String mustContain, String what) {
        List<FakeDevice.Received> got = dev.received(path);
        assertTrue(got.size() == 2, what + ": the request must reach the device twice, refused and resent, got " + got);
        assertTrue("Bearer tok1".equals(got.get(0).authorization()) && "Bearer tok2".equals(got.get(1).authorization()),
            what + ": the resend must carry the token of the new session, got " + got);
        assertTrue(got.get(1).body().equals(got.get(0).body()) && got.get(1).body().contains(mustContain),
            what + ": the resend must carry the same body as the request it repeats, got " + got);
    }

    private static void testClosedClientNeverLogsInAgain() throws Exception {
        try (FakeDevice dev = new FakeDevice()) {
            SimutClient client = new SimutClient(dev.config(0));
            client.commitAll("{\"alarms\":{}}", false, false, false);
            client.close();
            assertTrue(dev.logins.get() == 1 && dev.logouts.get() == 1, "close() must log out the one session");
            boolean refused = false;
            try {
                client.commitAll("{\"alarms\":{}}", false, false, false);
            } catch (SimutException ex) {
                refused = ex.getMessage().contains("closed");
            }
            assertTrue(refused, "a closed client must refuse to work");
            assertTrue(dev.logins.get() == 1, "a closed client must not open a new session, logins=" + dev.logins.get());
        }
    }

    private static void testHugeTimeoutsDoNotOverflow() throws Exception {
        assertTrue(SimutClient.saturatedNanos(Duration.ofSeconds(Long.MAX_VALUE)) == Long.MAX_VALUE, "saturate high");
        assertTrue(SimutClient.saturatedNanos(Duration.ofSeconds(-5)) == 0L, "negative is zero");
        assertTrue(SimutClient.saturatedNanos(Duration.ofMillis(1500)) == 1_500_000_000L, "exact when it fits");
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            // Device already online: must return at once instead of overflowing Duration.toNanos()
            client.waitForOnline(Duration.ofSeconds(Long.MAX_VALUE));
        }
    }

    private static void testConfigRejectsNonPositiveDurations() {
        URI base = URI.create("http://127.0.0.1:8080");
        expectIae(() -> new SimutConfig(base, "u", "p", Duration.ZERO, 0, null, null), "requestTimeout zero");
        expectIae(() -> new SimutConfig(base, "u", "p", Duration.ofSeconds(-1), 0, null, null), "requestTimeout negative");
        expectIae(() -> new SimutConfig(base, "u", "p", null, 0, Duration.ZERO, null), "rebootPollInterval zero");
        expectIae(() -> new SimutConfig(base, "u", "p", null, 0, null, Duration.ofSeconds(-1)), "rebootTimeout negative");
        // waitForOnline(null) falls back to rebootTimeout: zero gave up without a request, after the commit was applied
        expectIae(() -> new SimutConfig(base, "u", "p", null, 0, null, Duration.ZERO), "rebootTimeout zero");
        SimutConfig defaults = new SimutConfig(base, "u", "p", null, -3, null, null);
        assertTrue(defaults.requestTimeout().equals(Duration.ofSeconds(10)) && defaults.maxBusyRetries() == 0
            && defaults.rebootTimeout().equals(Duration.ofSeconds(45)), "null durations still take the defaults");
    }

    /**
     * The firmware keeps connections alive but drops one idle for 5 s (30 ms when another client waits). A POST
     * written into a connection at that instant is never read; the JDK resends only idempotent requests. This raw
     * server reproduces it deterministically: it answers the first request with keep-alive and closes the connection
     * the moment the second request arrives on it, without answering.
     */
    private static void testPostOnAConnectionTheDeviceJustClosedIsResentOnce() throws Exception {
        AtomicInteger requests = new AtomicInteger();
        AtomicInteger connections = new AtomicInteger();
        try (ServerSocket ss = new ServerSocket(0, 50, InetAddress.getLoopbackAddress())) {
            Thread server = new Thread(() -> {
                while (!ss.isClosed()) {
                    try (Socket sock = ss.accept()) {
                        int conn = connections.incrementAndGet();
                        InputStream in = sock.getInputStream();
                        OutputStream out = sock.getOutputStream();
                        readRequest(in);
                        requests.incrementAndGet();
                        String keep = conn == 1 ? "keep-alive" : "close";
                        out.write(("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\n"
                            + "Connection: " + keep + "\r\n\r\n{\"ok\":true}").getBytes(StandardCharsets.US_ASCII));
                        out.flush();
                        if (conn == 1 && readRequest(in)) {
                            requests.incrementAndGet(); // arrived on the reused connection: dropped unanswered
                        }
                    } catch (IOException ignored) {
                        // socket closed by the test or by the client
                    }
                }
            }, "dropping-device");
            server.setDaemon(true);
            server.start();

            HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
            HttpRequest post = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + ss.getLocalPort() + "/api/commit_all"))
                .header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString("_payload=%7B%7D"))
                .build();
            HttpResponse<String> first = SimutClient.sendOnceMoreIfClosedUnanswered(http, post);
            HttpResponse<String> second = SimutClient.sendOnceMoreIfClosedUnanswered(http, post);
            assertTrue(first.statusCode() == 200 && second.statusCode() == 200, "both POSTs must get an answer");
            assertTrue(requests.get() == 3 && connections.get() == 2,
                "the dropped POST must be resent once on a new connection: requests=" + requests.get()
                    + ", connections=" + connections.get());
        }
    }

    /** Reads one HTTP/1.1 request (headers + Content-Length body); false if the peer closed first. */
    private static boolean readRequest(InputStream in) throws IOException {
        ByteArrayOutputStream head = new ByteArrayOutputStream();
        int b;
        while ((b = in.read()) != -1) {
            head.write(b);
            byte[] h = head.toByteArray();
            int n = h.length;
            if (n >= 4 && h[n - 4] == '\r' && h[n - 3] == '\n' && h[n - 2] == '\r' && h[n - 1] == '\n') {
                String headers = head.toString(StandardCharsets.US_ASCII);
                int length = 0;
                for (String line : headers.split("\r\n")) {
                    if (line.toLowerCase(java.util.Locale.ROOT).startsWith("content-length:")) {
                        length = Integer.parseInt(line.substring("content-length:".length()).trim());
                    }
                }
                in.readNBytes(length);
                return true;
            }
        }
        return false;
    }

    /** The other side of the resend: an answer cut after its first byte means the device read the request. */
    private static void testAnswerCutAfterItsFirstByteIsNeverResent() throws Exception {
        AtomicInteger requests = new AtomicInteger();
        try (ServerSocket ss = new ServerSocket(0, 50, InetAddress.getLoopbackAddress())) {
            Thread server = new Thread(() -> {
                while (!ss.isClosed()) {
                    try (Socket sock = ss.accept()) {
                        if (readRequest(sock.getInputStream())) {
                            requests.incrementAndGet();
                            sock.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Le".getBytes(StandardCharsets.US_ASCII));
                            sock.getOutputStream().flush();
                        }
                    } catch (IOException ignored) {
                        // socket closed by the test or by the client
                    }
                }
            }, "cutting-device");
            server.setDaemon(true);
            server.start();
            HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
            HttpRequest post = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + ss.getLocalPort() + "/api/commit_all"))
                .POST(HttpRequest.BodyPublishers.ofString("_payload=%7B%7D"))
                .build();
            boolean failed = false;
            try {
                SimutClient.sendOnceMoreIfClosedUnanswered(http, post);
            } catch (IOException expected) {
                failed = true;
            }
            assertTrue(failed, "a cut answer must surface as IOException");
            assertTrue(requests.get() == 1, "a request the device read must not be resent, requests=" + requests.get());
        }
    }

    /** Missing identity fields or wrong types must raise SimutException, never come back as blanks or zeros. */
    private static void testMalformedAnswersFailInsteadOfBlankData() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            assertTrue("SIMU1".equals(client.getStatus().uid()), "control: a well-formed status parses");
            assertTrue(client.listUsers().size() == 1 && client.listSensors().isEmpty(), "control: well-formed lists parse");
            String[][] statusCases = {
                {"{}", "empty object"},
                {"{\"sys\":{\"uid\":\"SIMU1\"}}", "no cfg"},
                {"{\"sys\":{\"uid\":5,\"cfg\":\"0A1B2C3D\"}}", "uid not a string"},
                {"{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\",\"ntp\":\"yes\"}}", "ntp not a number"},
            };
            for (String[] c : statusCases) {
                dev.statusBody = c[0];
                expectMalformed(client::getStatus, "status with " + c[1]);
            }
            dev.usersBody = "[{\"id\":\"7\",\"name\":\"ana\",\"perms\":1}]";
            expectMalformed(client::listUsers, "user id as text (used to become 0, the admin's id)");
            dev.usersBody = "[{\"id\":7,\"name\":5,\"perms\":1}]";
            expectMalformed(client::listUsers, "user name as a number");
            dev.sensorsBody = "{}";
            expectMalformed(client::listSensors, "sensors without slots");
        }
    }

    private static void testDiagnosticResponses() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            var body = new AtomicReference<String>();
            dev.server.createContext("/api/term", ex -> FakeDevice.send(ex, 200, body.get(), null));
            // The simulator models successful HTTP sends. Failures carry a signed context.
            String failure = """
                {"active":true,"next":2,"dropped":0,"items":[
                  {"seq":1,"ep":0,"up":2,"line":"","tr":"HTTP","ok":false,"st":-1,"ms":50,
                   "plen":0,"tgt":"","hdr":"","pay":"","ctx":-207,"dnsMs":50,"tcpMs":0,"tlsMs":0,"httpMs":0}]}
                """;
            body.set(failure);
            var tel = TerminalSnapshot.Channel.TEL;
            var tx = (TerminalSnapshot.Telemetry) client.getTerminal(tel, 0).items().get(0);
            assertTrue(tx.trace().context() == -207 && tx.trace().dnsMs() == 50, "DNS failure context");
            body.set(failure.replace("\"dnsMs\":50,", ""));
            expectMalformed(() -> client.getTerminal(tel, 0), "incomplete HTTP trace");
            body.set(failure.replace("\"tcpMs\":0", "\"tcpMs\":-1"));
            expectMalformed(() -> client.getTerminal(tel, 0), "negative duration");

            String flash = """
                {"active":true,"next":2,"dropped":0,"items":[],"fso":1048576,"fss":1048576,"hm":[[255,2]],
                 "sum":{"er":2,"pr":0,"eb":8192,"pb":0,"mu":2000,"ov":2,"ex":0,"mt":1,"mo":1,"mf":2093056}}
                """;
            var channel = TerminalSnapshot.Channel.FLASH;
            body.set(flash);
            assertTrue(client.getTerminal(channel, 1).summary() instanceof TerminalSnapshot.FlashSummary summary
                && summary.sectorErases().equals(Map.of(255, 2)), "sparse flash map without new samples");
            for (String bad : List.of("[255]", "[255,1],[255,2]", "[0,0]", "[256,2]", "[0,1.5]")) {
                body.set(flash.replace("[255,2]", bad));
                expectMalformed(() -> client.getTerminal(channel, 1), "invalid sector/count pair " + bad);
            }
        }
    }

    private static void testRetrySleepIsCapped() {
        HttpHeaders huge = HttpHeaders.of(Map.of("Retry-After", List.of("2147483647")), (a, b) -> true);
        HttpHeaders five = HttpHeaders.of(Map.of("Retry-After", List.of(" 5 ")), (a, b) -> true);
        HttpHeaders junk = HttpHeaders.of(Map.of("Retry-After", List.of("soon")), (a, b) -> true);
        HttpHeaders none = HttpHeaders.of(Map.of(), (a, b) -> true);
        assertTrue(SimutClient.retrySleepSeconds(huge, 3) == SimutClient.MAX_RETRY_AFTER_SEC, "huge Retry-After is capped");
        assertTrue(SimutClient.retrySleepSeconds(five, 3) == 5, "a device value is kept");
        assertTrue(SimutClient.retrySleepSeconds(junk, 3) == 3 && SimutClient.retrySleepSeconds(none, 4) == 4,
            "unreadable or absent Retry-After falls back");
    }

    private static void testPinWithoutReadablePolicyIsCheckedBeforeAnyCommit() throws Exception {
        // PERM_USER_MGR without PERM_SYS_CONFIG: GET /api/config answers 403, the policy cannot be read, and the PIN
        // used to go out as typed. The firmware's users.actions reader ends the array at the first ']' and an action
        // at the first '}', even inside a string: in updateUserPermissions the "add" after the "del" vanished and the
        // account was lost. An empty PIN, for the firmware, removes the PIN.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.configStatus = 403;
            String[] bad = {"12]34", "12}34", "12\"34", "12\\34", "12,34", "12 34", "é123", "12\n34", "   ", "\t"};
            for (String pin : bad) {
                Throwable t = capture(() -> client.updateUserPermissions(3, "ana", SimutPermissions.PANEL_OPERATOR, pin));
                assertTrue(t instanceof IllegalArgumentException, "updateUserPermissions with PIN [" + show(pin)
                    + "] must be refused before any commit, got " + t + " (commits=" + dev.commits.get()
                    + ", accounts=" + dev.accounts + ")");
                expectIae(() -> client.createUser("bob", SimutPermissions.PANEL_OPERATOR, pin), "createUser with PIN [" + show(pin) + "]");
                expectIae(() -> client.setUserPin(3, pin, false), "setUserPin with PIN [" + show(pin) + "]");
            }
            assertTrue(dev.commits.get() == 0, "a refused PIN must not reach /api/commit_all, commits=" + dev.commits.get());
            assertTrue("ana".equals(dev.accounts.get(3)), "the account must still be there, accounts=" + dev.accounts);
            // control: a PIN the policy may accept still works, trimmed and upper-cased
            CreatedUser created = client.updateUserPermissions(3, "ana", SimutPermissions.PANEL_OPERATOR, " ab12 ");
            assertTrue("ana".equals(created.username()) && !dev.accounts.containsKey(3) && dev.accounts.containsValue("ana"),
                "control: a plain PIN must still re-create the account, accounts=" + dev.accounts);
            assertTrue(dev.lastPayload.contains("\"pin\":\"AB12\""), "control: the PIN goes out trimmed and upper-cased: " + dev.lastPayload);
            client.setUserPin(1, "9z9z", false);
            assertTrue(dev.lastPayload.contains("\"pin\":\"9Z9Z\""), "control: setUserPin sends the normalized PIN: " + dev.lastPayload);
        }
    }

    private static void testSensorNamesTheFirmwareWouldChangeAreRefused() throws Exception {
        // sanitizeName (WebManager_Calib.cpp) turns every control character, ',', '"' and '\' into a space, both when
        // /api/calib stores a name and when /api/sensors and /api/status serve it: the sensor would come back under
        // another name. A lone surrogate leaves as '?'.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            String[] bad = {"a,b", ",", "a\"b", "a\\b", "a\tb", "a\nb", "\u0001a", "a\uD800b", "a\uDC00b", "a\uD800", "\uDBFFa"};
            for (String name : bad) {
                expectIae(() -> client.renameSensors(Map.of(0, name), false), "renameSensors [" + show(name) + "]");
                expectIae(() -> client.renameSensorsLive(Map.of(0, name)), "renameSensorsLive [" + show(name) + "]");
            }
            assertTrue(dev.commits.get() == 0 && dev.calibs.get() == 0,
                "a refused name must not reach the device, commits=" + dev.commits.get() + ", calibs=" + dev.calibs.get());
            // control: what sanitizeName leaves alone goes out untouched (accents, braces, a surrogate pair)
            client.renameSensors(Map.of(0, "Câmara {fria} 😀"), false);
            client.renameSensorsLive(Map.of(1, "Câmara-1_a.b (x)"));
            assertTrue(dev.commits.get() == 1 && dev.calibs.get() == 1, "control: valid names must be sent");
        }
    }

    private static void testNumbersOutOfRangeOrFractionalAreMalformed() throws Exception {
        // intValue() and longValue() wrapped and truncated without a word: the user id 4294967296 became 0 (the admin's
        // id), 7.9 became 7 and the permission mask 4294967297 became 1.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.usersBody = "[{\"id\":2147483647,\"name\":\"ana\",\"perms\":65535},{\"id\":-2147483648,\"name\":\"bob\",\"perms\":0},"
                + "{\"id\":7.0,\"name\":\"eva\",\"perms\":1e2}]";
            List<SimutUser> users = client.listUsers();
            assertTrue(users.get(0).id() == Integer.MAX_VALUE && users.get(1).id() == Integer.MIN_VALUE
                    && users.get(2).id() == 7 && users.get(2).perms() == 100,
                "control: the int range edges and whole numbers written 7.0 or 1e2 must parse, got " + users);
            for (String id : new String[] {"4294967296", "2147483648", "-2147483649", "7.9", "1e30", "-0.5"}) {
                dev.usersBody = "[{\"id\":" + id + ",\"name\":\"ana\",\"perms\":1}]";
                expectMalformed(client::listUsers, "user id " + id);
            }
            dev.usersBody = "[{\"id\":7,\"name\":\"ana\",\"perms\":4294967297}]";
            expectMalformed(client::listUsers, "perms 2^32+1 (used to become 1)");

            dev.statusBody = "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\",\"uptime\":4294967295,\"pending\":3,\"ntp\":1},\"sensors\":[]}";
            assertTrue(client.getStatus().uptimeMs() == 4294967295L && client.getStatus().pendingTelemetry() == 3,
                "control: an uptime beyond the int range is a valid long");
            String[][] statusCases = {
                {"\"uptime\":1e30", "uptime beyond the long range"},
                {"\"uptime\":12.5", "fractional uptime"},
                {"\"pending\":4294967296", "pending beyond the int range"},
                {"\"pending\":2.5", "fractional pending"},
            };
            for (String[] c : statusCases) {
                dev.statusBody = "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\"," + c[0] + ",\"ntp\":1},\"sensors\":[]}";
                expectMalformed(client::getStatus, c[1]);
            }
        }
    }

    private static void testWaitForOnlineSleepsAreBoundedByTheDeadline() throws Exception {
        // An offline device and poll intervals the old sleep could not take: Duration.toMillis() overflowed for an
        // enormous one (ArithmeticException out of waitForOnline), and an interval longer than the budget slept past
        // the deadline.
        try (FakeDevice dev = new FakeDevice()) {
            dev.loginInitStatus = 503;
            for (Duration poll : new Duration[] {Duration.ofSeconds(Long.MAX_VALUE), Duration.ofSeconds(5)}) {
                SimutConfig cfg = new SimutConfig(dev.baseUri(), "server", "Server1234",
                    Duration.ofSeconds(5), 0, poll, Duration.ofSeconds(2));
                try (SimutClient client = new SimutClient(cfg)) {
                    long t0 = System.nanoTime();
                    Throwable t = capture(() -> {
                        client.waitForOnline(Duration.ofMillis(300));
                        return null;
                    });
                    long ms = (System.nanoTime() - t0) / 1_000_000;
                    assertTrue(t instanceof SimutException && t.getMessage().contains("did not come back online"),
                        "poll interval " + poll + ": waitForOnline must time out with SimutException, got " + t);
                    assertTrue(ms < 2500, "poll interval " + poll + ": the wait must end at its deadline, took " + ms + " ms");
                }
            }
            assertTrue(dev.loginInits.get() >= 2, "every wait must have probed the device, probes=" + dev.loginInits.get());
        }
    }

    private static void testWaitForOnlineProbesAtLeastOnce() throws Exception {
        // A deadline of zero, or of one nanosecond, was over before the loop began: waitForOnline gave up on a device that
        // was up without sending a single request (SimutConfig refuses a zero rebootTimeout for the same reason). The
        // deadline bounds the waiting between probes, never the first probe.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            Duration[] deadlines = {Duration.ZERO, Duration.ofNanos(1)};
            for (Duration deadline : deadlines) {
                int probesBefore = dev.loginInits.get();
                Throwable t = capture(() -> {
                    client.waitForOnline(deadline);
                    return null;
                });
                assertTrue(t == null, "waitForOnline(" + deadline + ") on a device that is up must return, got " + t);
                assertTrue(dev.loginInits.get() == probesBefore + 1,
                    "waitForOnline(" + deadline + ") must probe the device that is up once, probes=" + (dev.loginInits.get() - probesBefore));
            }
            // A device that is down: still one probe, and then it gives up at once (the poll interval is 50 ms, the deadline passed).
            dev.loginInitStatus = 503;
            for (Duration deadline : deadlines) {
                int probesBefore = dev.loginInits.get();
                long t0 = System.nanoTime();
                Throwable t = capture(() -> {
                    client.waitForOnline(deadline);
                    return null;
                });
                long ms = (System.nanoTime() - t0) / 1_000_000;
                assertTrue(t instanceof SimutException && t.getMessage().contains("did not come back online"),
                    "waitForOnline(" + deadline + ") on a device that is down must time out with SimutException, got " + t);
                assertTrue(dev.loginInits.get() == probesBefore + 1 && ms < 1000,
                    "waitForOnline(" + deadline + ") on a device that is down must probe once and give up, probes="
                        + (dev.loginInits.get() - probesBefore) + ", took " + ms + " ms");
            }
        }
    }

    private static void testForcedPasswordChangeRecoversFromALostSession() throws Exception {
        // handleApiForceChpass (WebManager_Auth.cpp) answers 403 both to a request with no valid session and to an account
        // with nothing pending, and the client logged in again only on a 401. A session ends after 15 min idle or when the same
        // account logs in elsewhere (allocSessionSlot gives its slot to the newest login): from then on every call got
        // the same 403 and the dead token was never dropped.
        try (FakeDevice dev = new FakeDevice();
             SimutClient a = new SimutClient(dev.config(0));
             SimutClient b = new SimutClient(dev.config(0))) {
            dev.loginRedirect = "/force_chpass";
            dev.changePending = true;
            assertTrue(!a.login() && !b.login(), "control: both logins of the account ask for the change");
            // The login of b took the session of a: the token of a is dead, and the device says so only with a 403.
            int loginsBefore = dev.logins.get();
            Throwable t = capture(() -> {
                a.changeForcedPassword("NovaSenha42");
                return null;
            });
            assertTrue(t == null, "a change after a lost session must go through, got " + t);
            assertTrue(dev.forcedChanges.get() == 2 && dev.logins.get() == loginsBefore + 1,
                "one 403, one relogin, one resend: requests=" + dev.forcedChanges.get() + ", logins " + loginsBefore
                    + " -> " + dev.logins.get());
            assertTrue(!dev.changePending && SimutClient.sha256Latin1Hex("NovaSenha42").equals(dev.acceptedPassword),
                "the device must hold the digest of the new password, pending=" + dev.changePending + ", got " + dev.acceptedPassword);
            assertTrue(SimutClient.sha256Latin1Hex("Server1234").equals(dev.lastLoginPass),
                "the relogin comes before the change, so it still sends the old password, got " + dev.lastLoginPass);
            // currentPassword follows the change: the next login sends the new digest
            a.logout();
            a.login();
            assertTrue(SimutClient.sha256Latin1Hex("NovaSenha42").equals(dev.lastLoginPass),
                "later logins must use the new password, got " + dev.lastLoginPass);
        }
    }

    private static void testForcedPasswordChangeWithNothingPendingReloginsOnceAndFails() throws Exception {
        // The other 403: the session is good and no change is pending. The answer is the same as for a lost session, so the
        // client logs in once more, sends once more and then throws SimutApiException(403), as before; the password stays.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            assertTrue(client.login(), "control: with nothing pending the login goes to /");
            for (int call = 1; call <= 2; call++) {
                int loginsBefore = dev.logins.get();
                int requestsBefore = dev.forcedChanges.get();
                Throwable t = capture(() -> {
                    client.changeForcedPassword("NovaSenha42");
                    return null;
                });
                assertTrue(t instanceof SimutApiException && ((SimutException) t).getStatusCode() == 403,
                    "call " + call + ": nothing pending must end as SimutApiException(403), got " + t);
                assertTrue(dev.forcedChanges.get() == requestsBefore + 2 && dev.logins.get() == loginsBefore + 1,
                    "call " + call + ": one resend after exactly one relogin, requests +" + (dev.forcedChanges.get() - requestsBefore)
                        + ", logins +" + (dev.logins.get() - loginsBefore));
                assertTrue(SimutClient.sha256Latin1Hex("Server1234").equals(dev.lastLoginPass),
                    "call " + call + ": a refused change must leave the password as it was, got " + dev.lastLoginPass);
            }
            // control: the token a refused call leaves behind is live, so a change the device now accepts needs no login
            dev.changePending = true;
            int loginsBefore = dev.logins.get();
            int requestsBefore = dev.forcedChanges.get();
            client.changeForcedPassword("OutraSenha42");
            assertTrue(dev.forcedChanges.get() == requestsBefore + 1 && dev.logins.get() == loginsBefore
                    && SimutClient.sha256Latin1Hex("OutraSenha42").equals(dev.acceptedPassword),
                "control: one request, no login, the new digest at the device: requests +" + (dev.forcedChanges.get() - requestsBefore)
                    + ", logins +" + (dev.logins.get() - loginsBefore) + ", accepted " + dev.acceptedPassword);
        }
    }

    private static void testForcedPasswordChangeOnASessionItOpenedDoesNotLogInTwice() throws Exception {
        // A 403 on a session that this very call opened cannot be a lost session: that session is live, so the 403 means
        // nothing is pending. Logging in again would cost the device one more password hash for the same answer.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            Throwable t = capture(() -> {
                client.changeForcedPassword("NovaSenha42");
                return null;
            });
            assertTrue(t instanceof SimutApiException && ((SimutException) t).getStatusCode() == 403,
                "nothing pending must end as SimutApiException(403), got " + t);
            assertTrue(dev.logins.get() == 1 && dev.forcedChanges.get() == 1,
                "a session opened by this call is live: one login and one request, got logins=" + dev.logins.get()
                    + ", requests=" + dev.forcedChanges.get());
        }
    }

    private static void testAlarmSlotOutOfRangeIsRefusedBeforeAnyRequest() throws Exception {
        // The firmware ignores an alarms.sensors entry whose idx is outside 0..15 with a 200 and nothing in "rejected":
        // the commit reads as applied and did nothing.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            expectIae(() -> client.setMaintenance(16, 60), "setMaintenance slot 16");
            expectIae(() -> client.setMaintenance(-1, 60), "setMaintenance slot -1");
            expectIae(() -> client.setAlarmEnabled(99, true), "setAlarmEnabled slot 99");
            expectIae(() -> client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0).temp(2.0, 8.0).build(),
                AlarmLimitsUpdate.forSlot(16).temp(2.0, 8.0).build())), "a batch whose second entry has slot 16");
            assertTrue(dev.commits.get() == 0, "a refused slot must not reach /api/commit_all, nor the valid entries of its batch");
            client.setMaintenance(15, 60);
            client.setMaintenance(0, 60);
            assertTrue(dev.commits.get() == 2, "control: slots 0 and 15 are valid, commits=" + dev.commits.get());
        }
    }

    private static void testAlarmLimitNullKeepsTheBoundOnTheWire() throws Exception {
        // Pins the wire form to the firmware's reader: jsonLimitPair (WebJsonSlice.h) takes null or an empty element of
        // "temp":[lo,hi] as "keep this bound", so ChannelLimit(null, 30.0) is "keep the minimum, set the maximum".
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(2)
                .temp(new ChannelLimit(null, 30.0)).hum(new ChannelLimit(10.0, null)).build()));
            assertTrue(dev.lastPayload.contains("\"temp\":[null,30.0]") && dev.lastPayload.contains("\"hum\":[10.0,null]"),
                "a null bound must go out as null: " + dev.lastPayload);
        }
    }

    private static void testAlarmLimitsGoOutInTheFormTheFirmwareReads() throws Exception {
        // jsonLimitValue() (WebJsonSlice.h) hands the raw token to parseFloatStrict() (SystemDefs_Validate.h): [+-]digits[.digits],
        // at most 15 digits, or a 400 "Alarm limit is not a number". Double.toString wrote 0.1 + 0.2 as 0.30000000000000004
        // (17 digits), 190.0 / 9.0 with 16 digits, 0.0005 as 5.0E-4 and 1.0E7 with an exponent. Such a limit now goes out as the
        // shortest decimal of the float the device keeps; one that already fits goes out as before (30.0, 50.0).
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0)
                .temp(0.1 + 0.2, 190.0 / 9.0).hum(0.0005, 50.0).press(-1.0E-4, 1.0E7).lux(5.551115123125783E-17, 30.0).build()));
            for (String pair : new String[] {"\"temp\":[0.3,21.11111]", "\"hum\":[0.0005,50.0]", "\"press\":[-0.0001,10000000]",
                    "\"lux\":[0,30.0]"}) {
                assertTrue(dev.lastPayload.contains(pair), "expected " + pair + " in " + dev.lastPayload);
            }
            int before = dev.commits.get();
            // No float of this size fits in 15 digits, and 1e39 is no float at all: refused before any request
            expectIae(() -> client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0).temp(1.0E15, 2.0E15).build())), "1e15");
            expectIae(() -> client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0).lux(0.0, 1.0E39).build())), "1e39");
            assertTrue(dev.commits.get() == before, "a limit the device cannot read must not reach /api/commit_all");
        }
    }

    private static void testAlarmLuxTakesAChannelLimitLikeTheOtherChannels() throws Exception {
        // temp, hum and press had a Builder overload taking a ChannelLimit; lux took only (double, double), so "keep one bound of
        // the lux limit" (a null side, which the firmware reads as keep: jsonLimitPair, WebJsonSlice.h) could not be asked.
        ChannelLimit keepMin = new ChannelLimit(null, 300.0);
        assertTrue(AlarmLimitsUpdate.forSlot(2).lux(keepMin).build().lux() == keepMin, "the Builder must keep the ChannelLimit it is given");
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(2).lux(keepMin).build()));
            assertTrue(dev.lastPayload.contains("\"lux\":[null,300.0]"), "a null minimum must go out as null: " + dev.lastPayload);
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(2).lux(new ChannelLimit(50.0, null)).build()));
            assertTrue(dev.lastPayload.contains("\"lux\":[50.0,null]"), "a null maximum must go out as null: " + dev.lastPayload);
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(2).lux(ChannelLimit.of(10.0, 500.0)).build()));
            assertTrue(dev.lastPayload.contains("\"lux\":[10.0,500.0]"), "both bounds must go out: " + dev.lastPayload);
            // as with the other channels, a null ChannelLimit leaves the channel out of the entry
            client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(2).lux(null).active(true).build()));
            assertTrue(!dev.lastPayload.contains("lux") && dev.lastPayload.contains("\"active\":true"),
                "a null limit must leave lux out of the entry: " + dev.lastPayload);
        }
    }

    // A busy retry sleeps for Retry-After (60 s at most) WHILE HOLDING the device lock, and close() needs that lock:
    // close(), registry.remove() and registry.close() waited out maxBusyRetries x Retry-After. The sleep must end when
    // the client is closed, and so must every polling loop. One test per path.

    private static void testCloseWakesTheBusyRetryOfTheFormPath() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.commitStatus = 503;
            dev.commitRetryAfter = "3";
            expectCloseEndsTheCall(client, () -> client.commitAll("{\"alarms\":{}}", false, false, false),
                () -> dev.commits.get() >= 1, "commit_all retry");
        }
    }

    private static void testCloseWakesTheBusyRetryOfTheJsonPath() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.calibStatus = 503;
            dev.calibRetryAfter = "3";
            expectCloseEndsTheCall(client, () -> {
                client.renameSensorsLive(Map.of(0, "Camara"));
                return null;
            }, () -> dev.calibs.get() >= 1, "calib retry");
        }
    }

    private static void testCloseEndsWaitForOnline() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.loginInitStatus = 503; // the device never comes back
            expectCloseEndsTheCall(client, () -> {
                client.waitForOnline(Duration.ofSeconds(30));
                return null;
            }, () -> dev.loginInits.get() >= 2, "waitForOnline");
        }
    }

    private static void testCloseEndsScanSensors() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.scanMs = 60_000; // a scan that never finishes
            expectCloseEndsTheCall(client, () -> client.scanSensors(Duration.ofSeconds(30)),
                () -> dev.scanResultReads.get() >= 2, "scanSensors");
        }
    }

    /** Runs {@code call} on its own thread, waits until it is asleep on the device, closes the client, expects both to end at once. */
    private static void expectCloseEndsTheCall(SimutClient client, Call call, BooleanSupplier reachedDevice, String what)
        throws Exception {
        AtomicReference<Throwable> outcome = new AtomicReference<>();
        CountDownLatch ended = new CountDownLatch(1);
        Thread caller = new Thread(() -> {
            try {
                call.run();
            } catch (Throwable t) {
                outcome.set(t);
            } finally {
                ended.countDown();
            }
        }, "sleeping-caller");
        caller.setDaemon(true);
        caller.start();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!reachedDevice.getAsBoolean()) {
            assertTrue(System.nanoTime() < deadline, what + ": the call never reached the device");
            Thread.sleep(10);
        }
        Thread.sleep(200); // it is now between two attempts, asleep
        long t0 = System.nanoTime();
        client.close();
        long closeMs = (System.nanoTime() - t0) / 1_000_000;
        assertTrue(closeMs < 1000, what + ": close() must not wait for the sleeping call, took " + closeMs + " ms");
        assertTrue(ended.await(1000, TimeUnit.MILLISECONDS), what + ": the call must end when the client is closed");
        Throwable t = outcome.get();
        assertTrue(t instanceof SimutException && t.getMessage().contains("closed"),
            what + ": the call must fail with SimutException 'closed', got " + t);
    }

    private static void testConcurrentScansAreSerialized() throws Exception {
        // SensorManager hands a finished scan to the first reader and forgets it, and answers "scanning" for a scanner
        // that is IDLE: two scans that interleave leave one thread polling until its timeout.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.scanMs = 800;
            CountDownLatch go = new CountDownLatch(1);
            List<Throwable> failures = Collections.synchronizedList(new ArrayList<>());
            List<Integer> found = Collections.synchronizedList(new ArrayList<>());
            List<Thread> scanners = new ArrayList<>();
            for (int i = 0; i < 2; i++) {
                Thread th = new Thread(() -> {
                    try {
                        go.await();
                        // 10 s: the second caller's timeout includes its wait for the first scan (about 0.9 s), and this test
                        // is about serialization, not about how close to its timeout a scan may run.
                        found.add(client.scanSensors(Duration.ofSeconds(10)).size());
                    } catch (Throwable t) {
                        failures.add(t);
                    }
                }, "scanner-" + i);
                th.setDaemon(true);
                th.start();
                scanners.add(th);
            }
            go.countDown();
            Thread.sleep(150); // the first scan is running
            // control: another call of the client must not wait for the scan, the device lock is free between polls
            long t0 = System.nanoTime();
            client.getStatus();
            long statusMs = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(statusMs < 400 && dev.scanning(),
                "control: getStatus must not wait for a scan, took " + statusMs + " ms, scan still running=" + dev.scanning());
            for (Thread th : scanners) {
                th.join(10_000);
            }
            assertTrue(failures.isEmpty(), "both concurrent scans must return their result, failures=" + failures);
            assertTrue(found.size() == 2 && found.get(0) == 1 && found.get(1) == 1, "each scan must find the sensor, got " + found);
            assertTrue(dev.scanStarts.get() == 2 && dev.scanBusyAnswers.get() == 0,
                "each caller must run its own scan, one after the other: starts=" + dev.scanStarts.get()
                    + ", busy answers=" + dev.scanBusyAnswers.get());
        }
    }

    // The three tests below share one setup: a first scan that holds the client's scan lock for as long as the test wants
    // (the fake device ends it on finishScan()), and a second caller that has to wait for it.

    private static void testScanGivesUpAtItsOwnTimeoutWhileWaitingForAnotherScan() throws Exception {
        // scanSensors waited for another scan in scanLock.lock() and began its timeout only once it held the lock: a call
        // that asked for 300 ms stayed for as long as the other scan lasted, and then ran a scan of its own.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            Running holder = startScanThatHoldsTheLock(dev, client);
            long t0 = System.nanoTime();
            Running waiter = new Running("scan-waiter", () -> client.scanSensors(Duration.ofMillis(300)));
            boolean ended = waiter.endsWithin(3000);
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(ended, "a scan that waits for another one must give up at its own timeout (300 ms), it was still waiting after "
                + ms + " ms");
            assertTrue(waiter.failure instanceof SimutException && waiter.failure.getMessage().contains("timed out"),
                "the waiter must fail with SimutException 'timed out', got " + waiter.failure + ", result=" + waiter.result);
            assertTrue(ms >= 250 && ms < 2000, "the waiter must give up at its timeout, not before it and not long after: took " + ms + " ms");
            assertTrue(dev.scanStarts.get() == 1, "a call that never got its turn must not start a scan, starts=" + dev.scanStarts.get());
            expectHolderEndsAndLockIsFree(dev, client, holder);
        }
    }

    private static void testScanTimeoutCountsTheWaitForAnotherScan() throws Exception {
        // The other half: a caller that got its turn polled for its WHOLE timeout from the moment it held the lock, so it
        // stayed for the wait and then for the timeout. Here the first scan is handed over after 1 s and the waiter's own
        // scan lasts 700 ms: its 1.5 s are over before that scan can end (at 1.7 s), so it must time out. With the clock
        // restarted at the lock it returned the sensor at about 1.8 s.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            Running holder = startScanThatHoldsTheLock(dev, client);
            dev.scanMs = 700; // the scan the waiter starts when it gets its turn
            long t0 = System.nanoTime();
            Running waiter = new Running("scan-waiter", () -> client.scanSensors(Duration.ofMillis(1500)));
            Thread.sleep(1000);
            dev.finishScan();
            boolean ended = waiter.endsWithin(5000);
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(ended, "the waiter must end, it was still running after " + ms + " ms");
            assertTrue(waiter.failure instanceof SimutException && waiter.failure.getMessage().contains("timed out"),
                "the wait for the other scan counts in the timeout: the call must time out, got " + waiter.failure
                    + ", result=" + waiter.result + " after " + ms + " ms");
            assertTrue(ms < 3000, "the waiter must give up at its deadline (1.5 s), took " + ms + " ms");
            assertTrue(dev.scanStarts.get() == 2, "control: the waiter got its turn and started its own scan, starts=" + dev.scanStarts.get());
            assertTrue(holder.endsWithin(5000) && holder.failure == null, "the first scan must return its sensor, failure=" + holder.failure);
        }
    }

    private static void testScanWaitEndsWhenTheCallerIsInterrupted() throws Exception {
        // lock() cannot be interrupted: a thread that waited for another scan ignored Thread.interrupt() until that scan ended.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            Running holder = startScanThatHoldsTheLock(dev, client);
            Running waiter = new Running("scan-waiter", () -> client.scanSensors(Duration.ofSeconds(30)));
            awaitCondition(() -> isParked(waiter.thread), "the second scan must be waiting for its turn");
            waiter.thread.interrupt();
            assertTrue(waiter.endsWithin(2000), "an interrupted wait for another scan must end at once, the thread is still waiting");
            assertTrue(waiter.failure instanceof SimutException && waiter.failure.getMessage().contains("Interrupted"),
                "the interrupted waiter must fail with SimutException 'Interrupted', got " + waiter.failure + ", result=" + waiter.result);
            assertTrue(waiter.interruptedAtEnd, "the interrupt flag must be kept for the caller");
            assertTrue(dev.scanStarts.get() == 1, "an interrupted call must not start a scan, starts=" + dev.scanStarts.get());
            expectHolderEndsAndLockIsFree(dev, client, holder);
        }
    }

    private static void testScanWithAnEnormousTimeoutStillWaitsForItsTurn() throws Exception {
        // The wait for the scan lock is a tryLock with the timeout in nanoseconds; Duration.toNanos() overflows past ~292
        // years (see testHugeTimeoutsDoNotOverflow) and so does a deadline written as now + budget. A caller with such a
        // timeout must neither give up at once nor be unable to run: it waits for the other scan and then scans.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.scanMs = 50;
            assertTrue(client.scanSensors(Duration.ofSeconds(Long.MAX_VALUE)).size() == 1, "control: an enormous timeout on a free lock");
            Running holder = startScanThatHoldsTheLock(dev, client);
            Running waiter = new Running("scan-waiter", () -> client.scanSensors(Duration.ofSeconds(Long.MAX_VALUE)));
            awaitCondition(() -> isParked(waiter.thread), "the second scan must be waiting for its turn");
            assertTrue(!waiter.endsWithin(300),
                "an enormous timeout must keep waiting for the other scan, it ended: failure=" + waiter.failure + ", result=" + waiter.result);
            dev.scanMs = 100; // the scan the waiter starts once it has its turn
            dev.finishScan();
            assertTrue(holder.endsWithin(5000) && holder.failure == null, "the first scan must return its sensor, failure=" + holder.failure);
            assertTrue(waiter.endsWithin(5000), "the waiter must get its turn and finish its scan");
            assertTrue(waiter.failure == null && waiter.result instanceof List<?> found && found.size() == 1,
                "the waiter must return its sensor, failure=" + waiter.failure + ", result=" + waiter.result);
        }
    }

    private static void testScanSensorsWithANonPositiveTimeoutIsRefusedBeforeAnyRequest() throws Exception {
        // POST /api/action?op=sensor_scan STARTS the scan on the board. A timeout of zero (or below) left no time to read its
        // result: the call started the scan, never asked for the result and threw a timeout, leaving the scanner running.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.scanMs = 0;
            for (Duration bad : new Duration[] {Duration.ZERO, Duration.ofNanos(-1), Duration.ofSeconds(-5)}) {
                Throwable t = capture(() -> client.scanSensors(bad));
                assertTrue(t instanceof IllegalArgumentException,
                    "scanSensors(" + bad + ") must be refused with IllegalArgumentException, got " + t);
            }
            int seen = dev.loginInits.get() + dev.logins.get() + dev.scanStarts.get() + dev.scanBusyAnswers.get()
                + dev.scanResultReads.get();
            assertTrue(seen == 0, "a refused timeout must not reach the device: login_init=" + dev.loginInits.get() + ", logins="
                + dev.logins.get() + ", scans started=" + dev.scanStarts.get() + ", result reads=" + dev.scanResultReads.get());
            // control: a positive timeout, and null (the 15 s default), still scan
            assertTrue(client.scanSensors(Duration.ofSeconds(5)).size() == 1, "control: a positive timeout scans");
            assertTrue(client.scanSensors(null).size() == 1, "control: null is the default timeout and scans");
        }
    }

    private static void testScanSensorsPollsAtLeastOnceWhateverItsTimeout() throws Exception {
        // The deadline was tested before the first poll: with a timeout already over when the loop began (one nanosecond, or one
        // that the wait for another scan had used up) the call started the scan on the board and gave up without asking for
        // its result once, which waitForOnline never does with its probe.
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.scanMs = 0; // the scan has ended by the time it is first asked
            int readsBefore = dev.scanResultReads.get();
            Throwable failure = null;
            List<ScanFoundSensor> found = null;
            try {
                found = client.scanSensors(Duration.ofNanos(1));
            } catch (Throwable ex) {
                failure = ex;
            }
            assertTrue(failure == null && found != null && found.size() == 1,
                "a scan already done at the first poll must be returned whatever the timeout, got " + (failure != null ? failure : found));
            assertTrue(dev.scanResultReads.get() == readsBefore + 1, "one poll, got " + (dev.scanResultReads.get() - readsBefore));
            // a scan still running at the first poll: it is asked once, then the call gives up at once, with the timeout
            dev.scanMs = 60_000;
            readsBefore = dev.scanResultReads.get();
            long t0 = System.nanoTime();
            Throwable late = capture(() -> client.scanSensors(Duration.ofNanos(1)));
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(late instanceof SimutException && late.getMessage().contains("timed out"),
                "a scan still running when the timeout is over must end with SimutException 'timed out', got " + late);
            assertTrue(dev.scanResultReads.get() == readsBefore + 1 && ms < 1000,
                "the result of the scan it started must be asked for once before it gives up, reads +"
                    + (dev.scanResultReads.get() - readsBefore) + ", took " + ms + " ms");
        }
    }

    /** Starts a scan that lasts until {@link FakeDevice#finishScan()}, and returns once it holds the scan lock and polls. */
    private static Running startScanThatHoldsTheLock(FakeDevice dev, SimutClient client) throws Exception {
        dev.scanMs = 60_000;
        Running holder = new Running("scan-holder", () -> client.scanSensors(Duration.ofSeconds(30)));
        awaitCondition(() -> dev.scanResultReads.get() >= 1, "the first scan must be polling the device");
        return holder;
    }

    /** A waiter that gave up or was interrupted must leave the scan that held the lock, and the lock itself, as they were. */
    private static void expectHolderEndsAndLockIsFree(FakeDevice dev, SimutClient client, Running holder) throws Exception {
        dev.finishScan();
        assertTrue(holder.endsWithin(5000), "the first scan must end once the device has finished it");
        assertTrue(holder.failure == null && holder.result instanceof List<?> found && found.size() == 1,
            "the first scan must return its sensor, failure=" + holder.failure + ", result=" + holder.result);
        int startsBefore = dev.scanStarts.get();
        dev.scanMs = 100;
        List<ScanFoundSensor> later = client.scanSensors(Duration.ofSeconds(5));
        assertTrue(later.size() == 1 && dev.scanStarts.get() == startsBefore + 1,
            "the lock must be free again, so that a later scan runs: starts=" + dev.scanStarts.get());
    }

    /** A call running on its own daemon thread: how it ended, and whether the thread still had its interrupt flag then. */
    private static final class Running {
        final Thread thread;
        final CountDownLatch ended = new CountDownLatch(1);
        volatile Object result;
        volatile Throwable failure;
        volatile boolean interruptedAtEnd;

        Running(String name, Call call) {
            thread = new Thread(() -> {
                try {
                    result = call.run();
                } catch (Throwable t) {
                    failure = t;
                } finally {
                    interruptedAtEnd = Thread.currentThread().isInterrupted();
                    ended.countDown();
                }
            }, name);
            thread.setDaemon(true);
            thread.start();
        }

        boolean endsWithin(long millis) throws InterruptedException {
            return ended.await(millis, TimeUnit.MILLISECONDS);
        }
    }

    private static boolean isParked(Thread thread) {
        Thread.State state = thread.getState();
        return state == Thread.State.WAITING || state == Thread.State.TIMED_WAITING;
    }

    /** Observes {@code condition} until it holds, and fails after 5 s: waiting for something is watching for it, not sleeping. */
    private static void awaitCondition(BooleanSupplier condition, String what) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!condition.getAsBoolean()) {
            assertTrue(System.nanoTime() < deadline, what + ": not reached within 5 s");
            Thread.sleep(10);
        }
    }

    private static void testCrcThatDiffersOnlyInCaseIsTheCrcAlreadyKnown() throws Exception {
        // Mutant: the "already known" test of syncIfConfigChangedAsync compares the two CRCs with equals(). X-SIMUT-Cfg is hexadecimal text and
        // the SDK compares CRCs without regard to case (docs/MANUAL.md): 3f2a91c4 and 3F2A91C4 are one CRC, and a server that stores or
        // forwards it may change its case. Compared as plain text they look like a change, and each such POST would read the whole device
        // (a fetchSnapshot) for a configuration that has not changed.
        try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.register("SIMU1", dev.config(0));
            AtomicInteger delivered = new AtomicInteger();
            String[][] sameCrc = {{"3f2a91c4", "3F2A91C4"}, {"3F2A91C4", "3f2a91c4"}, {"3F2a91C4", "3f2A91c4"}, {"3F2A91C4", "3F2A91C4"}};
            for (String[] pair : sameCrc) {
                String what = "incoming " + pair[0] + ", known " + pair[1];
                boolean ran = awaitResult(reg.syncIfConfigChangedAsync("SIMU1", pair[0], pair[1], snap -> delivered.incrementAndGet()), what);
                assertTrue(!ran && dev.statusReads.get() == 0 && delivered.get() == 0,
                    what + ": the same CRC must not start a collection, ran=" + ran + ", status reads=" + dev.statusReads.get()
                        + ", delivered=" + delivered.get());
            }
            // control: a CRC that differs in more than case does read the device, so the checks above could have failed
            dev.cfgCrc = "3F2A91C5";
            assertTrue(awaitResult(reg.syncIfConfigChangedAsync("SIMU1", "3F2A91C5", "3f2a91c4", snap -> delivered.incrementAndGet()),
                    "control: a different CRC"), "control: a CRC that differs in more than case must start a collection");
            assertTrue(dev.statusReads.get() == 1 && delivered.get() == 1,
                "control: the different CRC must be read once, status reads=" + dev.statusReads.get() + ", delivered=" + delivered.get());
        }
    }

    private static void testFollowUpCrcThatDiffersOnlyInCaseJoinsTheFollowUp() throws Exception {
        // A call whose CRC is the queued follow-up's in other letter case is the same CRC (the firmware sends it in upper
        // case; a proxy or a hand-written client may not) and joins that follow-up as it is. Compared with equals, it
        // looked newer and replaced the follow-up's callback with its own: a mutant that survived every suite.
        try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.register("SIMU1", dev.config(0));
            dev.cfgCrc = "CRC00001";
            List<String> delivered = Collections.synchronizedList(new ArrayList<>());
            CountDownLatch firstRead = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> first = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                firstRead.countDown();
                awaitQuietly(release);
            });
            assertTrue(firstRead.await(5, TimeUnit.SECONDS), "the first collection must have read the device");
            dev.cfgCrc = "CRC0000A";
            CompletableFuture<Boolean> followUp = reg.syncIfConfigChangedAsync("SIMU1", "CRC0000A", "CRC00001",
                snap -> delivered.add("upper"));
            CompletableFuture<Boolean> sameInLowerCase = reg.syncIfConfigChangedAsync("SIMU1", "crc0000a", "CRC00001",
                snap -> delivered.add("lower"));
            assertTrue(sameInLowerCase == followUp, "the same CRC in lower case must join the queued follow-up");
            release.countDown();
            assertTrue(first.get(5, TimeUnit.SECONDS) && followUp.get(5, TimeUnit.SECONDS), "both futures must resolve true");
            assertTrue(delivered.equals(List.of("upper")),
                "the follow-up keeps the callback of the call that queued it: " + delivered);
        }
    }

    private static void testNewerCrcDuringASyncQueuesOneFollowUp() throws Exception {
        // The collection in flight may have read the device BEFORE the change a later POST announces. A call with a newer
        // CRC used to get that collection's future back: it resolved true, its onUpdated never ran, and the server kept
        // a snapshot older than the CRC it believed to hold.
        try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.register("SIMU1", dev.config(0));
            dev.cfgCrc = "CRC00001";
            List<String> delivered = Collections.synchronizedList(new ArrayList<>());
            AtomicBoolean firstReturned = new AtomicBoolean();
            AtomicBoolean followUpAfterFirst = new AtomicBoolean();
            CountDownLatch firstRead = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> first = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                delivered.add("first:" + snap.status().cfgCrc());
                firstRead.countDown();
                awaitQuietly(release);
                firstReturned.set(true);
            });
            assertTrue(firstRead.await(5, TimeUnit.SECONDS), "the first collection must have read the device");

            dev.cfgCrc = "CRC00002"; // the panel changes while the first collection is still delivering its snapshot
            assertTrue(reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> delivered.add("dup")) == first,
                "control: the CRC that started the collection still shares its future");
            CompletableFuture<Boolean> second = reg.syncIfConfigChangedAsync("SIMU1", "CRC00002", "CRC00001",
                snap -> delivered.add("second:" + snap.status().cfgCrc()));
            assertTrue(second != first, "a newer CRC must not get the future of a collection that read the device before the "
                + "change (its onUpdated would never run), delivered=" + delivered);

            dev.cfgCrc = "CRC00003"; // changed again: this call joins the follow-up already queued, as the most recent
            CompletableFuture<Boolean> third = reg.syncIfConfigChangedAsync("SIMU1", "CRC00003", "CRC00001", snap -> {
                followUpAfterFirst.set(firstReturned.get());
                delivered.add("third:" + snap.status().cfgCrc());
            });
            assertTrue(third == second, "calls that arrive while a follow-up waits must share that one follow-up");
            assertTrue(reg.syncIfConfigChangedAsync("SIMU1", "CRC00003", "CRC00001", snap -> delivered.add("dup")) == second,
                "the CRC of the waiting follow-up shares its future");
            assertTrue(!second.isDone() && dev.statusReads.get() == 1,
                "the follow-up must wait for the running collection, status reads=" + dev.statusReads.get());

            release.countDown();
            assertTrue(first.get(5, TimeUnit.SECONDS) && second.get(5, TimeUnit.SECONDS), "both futures must resolve true");
            assertTrue(delivered.equals(List.of("first:CRC00001", "third:CRC00003")),
                "the first collection delivers what it read, the ONE follow-up the state after the last change: " + delivered);
            assertTrue(followUpAfterFirst.get(), "the follow-up must start after the first onUpdated has returned");
            assertTrue(dev.statusReads.get() == 2, "two collections, not one per call: status reads=" + dev.statusReads.get());

            // nothing is left in flight: the next change starts a collection of its own
            dev.cfgCrc = "CRC00004";
            assertTrue(reg.syncIfConfigChangedAsync("SIMU1", "CRC00004", "CRC00003",
                snap -> delivered.add("fourth:" + snap.status().cfgCrc())).get(5, TimeUnit.SECONDS),
                "a later call must run a collection of its own");
            assertTrue(delivered.size() == 3 && "fourth:CRC00004".equals(delivered.get(2)) && dev.statusReads.get() == 3,
                "the later call delivers a fresh snapshot: " + delivered);
        }
    }

    private static void testFollowUpIsNotHeldBackByTheCooldown() throws Exception {
        // The follow-up was accepted while the first collection ran, before that one stamped the cooldown; it is the one
        // extra collection a burst can cause. Calls after both ended are inside the window and suppressed as before.
        try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.setSyncCooldown(Duration.ofSeconds(30));
            reg.register("SIMU1", dev.config(0));
            CountDownLatch inCallback = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> first = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                inCallback.countDown();
                awaitQuietly(release);
            });
            assertTrue(inCallback.await(5, TimeUnit.SECONDS), "the first collection must be running");
            AtomicBoolean followUpRan = new AtomicBoolean();
            CompletableFuture<Boolean> second = reg.syncIfConfigChangedAsync("SIMU1", "CRC00002", "CRC00001", snap -> followUpRan.set(true));
            assertTrue(second != first, "a newer CRC must queue a follow-up even with a cooldown set");
            release.countDown();
            assertTrue(first.get(5, TimeUnit.SECONDS) && second.get(5, TimeUnit.SECONDS) && followUpRan.get(),
                "the follow-up must run, ran=" + followUpRan.get());
            assertTrue(!reg.syncIfConfigChangedAsync("SIMU1", "CRC00003", "CRC00002", snap -> { }).get(5, TimeUnit.SECONDS),
                "a call inside the cooldown after both collections is suppressed");
        }
    }

    private static void testQueuedFollowUpFailsWhenTheClientIsDropped() throws Exception {
        // remove(), register() over the same uid and close() drop the client: the follow-up queued behind a running
        // collection must neither run against it nor stay pending for ever. It must fail WHEN the client is dropped, with
        // the registry's own reason, while the first collection is still blocked in its callback. Without the drop it
        // fails only after that collection ends (the callback gives up after 5 s) and then runs against the closed client:
        // "SimutClient is closed", also a SimutException. A check that waited 5 s for any SimutException passed that
        // outcome whenever the two 5 s waits ended in that order (register() over a wrong owner passed 4 runs of 4).
        for (String how : new String[] {"remove", "register", "close"}) {
            String reason = "remove".equals(how) ? "removed" : "register".equals(how) ? "replaced" : "closed";
            try (FakeDevice dev = new FakeDevice()) {
                SimutClientRegistry reg = new SimutClientRegistry();
                try {
                    reg.register("SIMU1", dev.config(0));
                    CountDownLatch inCallback = new CountDownLatch(1);
                    CountDownLatch release = new CountDownLatch(1);
                    CompletableFuture<Boolean> running = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                        inCallback.countDown();
                        awaitQuietly(release);
                    });
                    assertTrue(inCallback.await(5, TimeUnit.SECONDS), how + ": the first collection must be running");
                    AtomicBoolean followUpRan = new AtomicBoolean();
                    CompletableFuture<Boolean> queued = reg.syncIfConfigChangedAsync("SIMU1", "CRC00002", "CRC00001",
                        snap -> followUpRan.set(true));
                    assertTrue(queued != running && !queued.isDone(), how + ": a newer CRC must queue a follow-up");
                    if ("remove".equals(how)) {
                        reg.remove("SIMU1");
                    } else if ("register".equals(how)) {
                        reg.register("SIMU1", dev.config(0));
                    } else {
                        reg.close();
                    }
                    expectDroppedFollowUp(queued, reason, how + ": the queued follow-up");
                    release.countDown();
                    assertTrue(running.get(5, TimeUnit.SECONDS), how + ": the running collection still completes");
                    Thread.sleep(150); // a follow-up that wrongly started would have read the device by now
                    assertTrue(!followUpRan.get() && dev.statusReads.get() == 1,
                        how + ": the follow-up must not run, ran=" + followUpRan.get() + ", status reads=" + dev.statusReads.get());
                } finally {
                    reg.close();
                }
            }
        }
    }

    private static void testFollowUpThatRunsIsTheCollectionInFlight() throws Exception {
        // When a collection ends, its follow-up takes its place in inFlightSyncs (run() returns current.next). A call that
        // arrives while the follow-up RUNS must find it there: the same CRC shares its future, another CRC queues behind
        // it. With the entry gone (run() returning null) the follow-up still ran, but unseen, and every call meanwhile
        // started a collection of its own beside it.
        try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.register("SIMU1", dev.config(0));
            List<String> delivered = Collections.synchronizedList(new ArrayList<>());
            AtomicBoolean followUpReturned = new AtomicBoolean();
            AtomicBoolean thirdAfterFollowUp = new AtomicBoolean();
            CountDownLatch firstRunning = new CountDownLatch(1);
            CountDownLatch releaseFirst = new CountDownLatch(1);
            CountDownLatch followUpRunning = new CountDownLatch(1);
            CountDownLatch releaseFollowUp = new CountDownLatch(1);
            CompletableFuture<Boolean> first = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                firstRunning.countDown();
                awaitQuietly(releaseFirst);
            });
            assertTrue(firstRunning.await(5, TimeUnit.SECONDS), "the first collection must be running");
            CompletableFuture<Boolean> followUp = reg.syncIfConfigChangedAsync("SIMU1", "CRC00002", "CRC00001", snap -> {
                delivered.add("follow-up");
                followUpRunning.countDown();
                awaitQuietly(releaseFollowUp);
                followUpReturned.set(true);
            });
            assertTrue(followUp != first && !followUp.isDone(), "a newer CRC must queue a follow-up");

            releaseFirst.countDown();
            assertTrue(awaitResult(first, "the first collection"), "the first collection must deliver");
            // The follow-up's onUpdated is being run, so run() has already promoted it: it is the collection in flight now.
            assertTrue(followUpRunning.await(5, TimeUnit.SECONDS), "the follow-up must start when the first collection ends");
            assertTrue(!followUp.isDone() && dev.statusReads.get() == 2,
                "control: the follow-up has read the device and waits in its onUpdated, status reads=" + dev.statusReads.get());

            CompletableFuture<Boolean> sameCrc = reg.syncIfConfigChangedAsync("SIMU1", "CRC00002", "CRC00001",
                snap -> delivered.add("same CRC"));
            assertTrue(sameCrc == followUp, "the CRC of the running follow-up must share its future, not start a collection "
                + "beside it: status reads=" + dev.statusReads.get() + ", delivered=" + delivered);
            CompletableFuture<Boolean> third = reg.syncIfConfigChangedAsync("SIMU1", "CRC00003", "CRC00002", snap -> {
                thirdAfterFollowUp.set(followUpReturned.get());
                delivered.add("third");
            });
            assertTrue(third != followUp && !third.isDone(),
                "another CRC must queue behind the running follow-up, not run beside it: delivered=" + delivered);
            Thread.sleep(150); // a collection started beside the follow-up would have read the device by now
            assertTrue(dev.statusReads.get() == 2 && delivered.equals(List.of("follow-up")),
                "no collection may run beside the follow-up: status reads=" + dev.statusReads.get() + ", delivered=" + delivered);

            releaseFollowUp.countDown();
            assertTrue(awaitResult(followUp, "the follow-up") && awaitResult(third, "the call queued behind it"),
                "both futures must resolve true");
            assertTrue(delivered.equals(List.of("follow-up", "third")) && thirdAfterFollowUp.get() && dev.statusReads.get() == 3,
                "the queued call runs once, after the follow-up has returned: status reads=" + dev.statusReads.get()
                    + ", delivered=" + delivered + ", after the follow-up=" + thirdAfterFollowUp.get());
        }
    }

    private static void testRefusedTaskFailsItsFutureAndLeavesNothingInFlight() throws Exception {
        // start(): an executor that is shut down or saturated throws from execute(). The collection it refused will never
        // run, so its future must fail and it must leave inFlightSyncs. Left there, it answered every later call with the
        // same CRC with its failed future, and made every call with another CRC queue a follow-up behind a collection that
        // never runs: pending for ever. Two cases: the very first collection is refused, and a follow-up is.
        for (int refusedTask : new int[] {1, 2}) {
            String what = "executor refusing task " + refusedTask;
            RefusingExecutor executor = new RefusingExecutor(refusedTask);
            try (FakeDevice dev = new FakeDevice(); SimutClientRegistry reg = new SimutClientRegistry(executor)) {
                reg.register("SIMU1", dev.config(0));
                List<String> delivered = Collections.synchronizedList(new ArrayList<>());
                String refusedCrc;
                CompletableFuture<Boolean> refused;
                if (refusedTask == 1) {
                    refusedCrc = "CRC00001";
                    refused = reg.syncIfConfigChangedAsync("SIMU1", refusedCrc, "OLD00000", snap -> delivered.add("refused"));
                } else {
                    CountDownLatch running = new CountDownLatch(1);
                    CountDownLatch release = new CountDownLatch(1);
                    CompletableFuture<Boolean> first = reg.syncIfConfigChangedAsync("SIMU1", "CRC00001", "OLD00000", snap -> {
                        delivered.add("first");
                        running.countDown();
                        awaitQuietly(release);
                    });
                    assertTrue(running.await(5, TimeUnit.SECONDS), what + ": the first collection must be running");
                    refusedCrc = "CRC00002";
                    refused = reg.syncIfConfigChangedAsync("SIMU1", refusedCrc, "CRC00001", snap -> delivered.add("refused"));
                    assertTrue(refused != first && !refused.isDone(), what + ": a newer CRC must queue a follow-up");
                    release.countDown();
                    assertTrue(awaitResult(first, what + ": the first collection"), what + ": the first collection must deliver");
                }
                expectFailure(refused, RejectedExecutionException.class, what + ": the future of the refused collection");
                int readsOfTheRefusedOne = refusedTask == 1 ? 0 : 1; // only the first collection of case 2 read the device
                assertTrue(dev.statusReads.get() == readsOfTheRefusedOne && !delivered.contains("refused"),
                    what + ": a refused collection must not run: status reads=" + dev.statusReads.get() + ", delivered=" + delivered);

                // Nothing is left in flight: the CRC of the refused collection starts one of its own, and another CRC after it.
                assertTrue(awaitResult(reg.syncIfConfigChangedAsync("SIMU1", refusedCrc, "OLD00000", snap -> delivered.add("again")),
                    what + ": the next call with the refused CRC"), what + ": the next call must run a collection of its own");
                assertTrue(awaitResult(reg.syncIfConfigChangedAsync("SIMU1", "CRC00009", refusedCrc, snap -> delivered.add("other")),
                    what + ": the call after it"), what + ": the call after it must run a collection of its own");
                assertTrue(delivered.contains("again") && delivered.contains("other") && !delivered.contains("refused")
                        && dev.statusReads.get() == readsOfTheRefusedOne + 2,
                    what + ": both later calls must read the device once each: status reads=" + dev.statusReads.get()
                        + ", delivered=" + delivered);
            } finally {
                executor.shutdownNow();
            }
        }
    }

    /** An executor that refuses its {@code refusedTask}-th task (1 is the first), as a shut-down or saturated one does. */
    private static final class RefusingExecutor extends ThreadPoolExecutor {
        private final int refusedTask;
        private final AtomicInteger tasks = new AtomicInteger();

        RefusingExecutor(int refusedTask) {
            super(0, Integer.MAX_VALUE, 5, TimeUnit.SECONDS, new SynchronousQueue<>(), r -> {
                Thread t = new Thread(r, "refusing-executor-worker");
                t.setDaemon(true);
                return t;
            });
            this.refusedTask = refusedTask;
        }

        @Override
        public void execute(Runnable task) {
            if (tasks.incrementAndGet() == refusedTask) {
                throw new RejectedExecutionException("task " + refusedTask + " refused by the test executor");
            }
            super.execute(task);
        }
    }

    private static void awaitQuietly(CountDownLatch latch) {
        try {
            latch.await(5, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /** The value of a future that must resolve, or an AssertionError that says how it did not. */
    private static boolean awaitResult(CompletableFuture<Boolean> future, String what) throws Exception {
        try {
            return future.get(5, TimeUnit.SECONDS);
        } catch (ExecutionException failed) {
            throw new AssertionError(what + ": the future failed with " + failed.getCause(), failed.getCause());
        } catch (TimeoutException pending) {
            throw new AssertionError(what + ": the future is still pending after 5 s");
        }
    }

    private static void expectFailure(CompletableFuture<Boolean> future, Class<? extends Throwable> cause, String what)
        throws Exception {
        try {
            Object value = future.get(5, TimeUnit.SECONDS);
            throw new AssertionError(what + ": expected a failed future, got " + value);
        } catch (ExecutionException expected) {
            assertTrue(cause.isInstance(expected.getCause()), what + ": expected " + cause.getSimpleName() + ", got " + expected.getCause());
        } catch (TimeoutException pending) {
            throw new AssertionError(what + ": still pending after 5 s, expected it to fail with " + cause.getSimpleName());
        }
    }

    /**
     * A follow-up the registry dropped fails at once, with its own reason ("was {@code reason} before the queued
     * synchronization could start"): the collection it waited behind is still running, so nothing else can fail it.
     */
    private static void expectDroppedFollowUp(CompletableFuture<Boolean> future, String reason, String what) throws Exception {
        try {
            Object value = future.get(1, TimeUnit.SECONDS);
            throw new AssertionError(what + ": expected a failed future, got " + value);
        } catch (ExecutionException expected) {
            Throwable cause = expected.getCause();
            assertTrue(cause instanceof SimutException
                    && cause.getMessage().contains("was " + reason + " before the queued synchronization could start"),
                what + ": expected the registry's '" + reason + "' reason, got " + cause);
        } catch (TimeoutException pending) {
            throw new AssertionError(what + ": still pending 1 s after the drop, while the first collection runs");
        }
    }

    private interface Call {
        Object run() throws Exception;
    }

    private static void expectMalformed(Call call, String what) throws Exception {
        try {
            Object result = call.run();
            throw new AssertionError(what + ": expected SimutException, got " + result);
        } catch (SimutException expected) {
            assertTrue(expected.getMessage().startsWith("Malformed SIMUT response"), what + ": " + expected.getMessage());
        }
    }

    private static Throwable capture(Call call) {
        try {
            call.run();
            return null;
        } catch (Throwable t) {
            return t;
        }
    }

    /** A string with its control characters and surrogates spelled out, for failure messages. */
    private static String show(String s) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c < 0x20 || Character.isSurrogate(c)) sb.append(String.format("<U+%04X>", (int) c));
            else sb.append(c);
        }
        return sb.toString();
    }

    private static void expectIae(Runnable r, String what) {
        try {
            r.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError(what + ": expected IllegalArgumentException before any request");
    }

    private static void testResetUserPasswordOnOwnAccountAdoptsNewPassword() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"],\"creds\":[{\"u\":\"server\",\"p\":\"TempPass1\"}]}",
                null);
            IssuedCredential cred = client.resetUserPassword(1);
            assertTrue(cred.username().equals("server") && cred.password().equals("TempPass1"), "reset cred: " + cred);
            int loginsBefore = dev.logins.get();
            client.getStatus();
            assertTrue(dev.logins.get() == loginsBefore + 1, "token must be dropped after own-account reset");
            assertTrue(dev.lastLoginPass.equals(SimutClient.sha256Latin1Hex("TempPass1")),
                "next login must use new temporary password, got " + dev.lastLoginPass);

            // Resetting another account (including different case) keeps currentPassword and session token.
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"],\"creds\":[{\"u\":\"SERVER\",\"p\":\"OtherPass2\"}]}",
                null);
            client.resetUserPassword(3);
            int loginsAfterOther = dev.logins.get();
            client.getStatus();
            assertTrue(dev.logins.get() == loginsAfterOther, "resetting another account must keep the session");
        }
    }

    private static void testUpdateUserPermissionsOnOwnAccountAdoptsNewPassword() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 200, "{\"status\":\"dry\",\"reboot\":false,\"applied\":[\"users\"]}", null);
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"],\"creds\":[{\"u\":\"server\",\"p\":\"TempPerm1\"}]}",
                null);
            CreatedUser created = client.updateUserPermissions(1, "server", SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT, null);
            assertTrue(created.temporaryPassword().equals("TempPerm1"), "updateUserPermissions cred: " + created);
            int loginsBefore = dev.logins.get();
            client.getStatus();
            assertTrue(dev.logins.get() == loginsBefore + 1, "token must be dropped after own-account updateUserPermissions");
            assertTrue(dev.lastLoginPass.equals(SimutClient.sha256Latin1Hex("TempPerm1")),
                "next login must use new temporary password, got " + dev.lastLoginPass);

            // Re-creating another account keeps currentPassword and session token.
            dev.script("/api/commit_all", 200, "{\"status\":\"dry\",\"reboot\":false,\"applied\":[\"users\"]}", null);
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"],\"creds\":[{\"u\":\"ana\",\"p\":\"OtherPerm2\"}]}",
                null);
            client.updateUserPermissions(3, "ana", SimutPermissions.PANEL_OPERATOR, null);
            int loginsAfterOther = dev.logins.get();
            client.getStatus();
            assertTrue(dev.logins.get() == loginsAfterOther, "updating another account must keep the session");
        }
    }

    private static void testCommitAllSectionNamesAreRefusedInUserAndSensorNames() throws Exception {
        String[] sections = {"sys", "slots", "calib", "alarms", "net", "users"};
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            for (String section : sections) {
                expectIae(() -> SimutClient.validateUserName(section), "validateUserName(" + section + ")");
                expectIae(() -> SimutClient.validateUserName(" " + section + " "), "validateUserName(trimmed " + section + ")");
                expectIae(() -> SimutClient.validateSensorName(section), "validateSensorName(" + section + ")");
                expectIae(() -> client.createUser(section, SimutPermissions.PANEL_OPERATOR, null),
                    "createUser(" + section + ")");
                expectIae(() -> client.updateUserPermissions(3, section, SimutPermissions.PANEL_OPERATOR, null),
                    "updateUserPermissions(" + section + ")");
                expectIae(() -> client.renameSensors(Map.of(0, section), false),
                    "renameSensors(" + section + ")");
                expectIae(() -> client.renameSensorsLive(Map.of(0, section)),
                    "renameSensorsLive(" + section + ")");
            }
            assertTrue(dev.commits.get() == 0 && dev.calibs.get() == 0,
                "section names must be refused before any request, commits=" + dev.commits.get() + ", calibs=" + dev.calibs.get());
            for (String ok : new String[] {"Net", "SYS", "net1", "my_users"}) {
                SimutClient.validateUserName(ok);
                SimutClient.validateSensorName(ok);
            }
        }
    }

    private static void testCommitAllPayloadLimitAndFlags() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            // Exact 6144 UTF-8 bytes succeeds; 6145 bytes is refused before any network request.
            String prefix = "{\"sys\":{\"name\":\"";
            String suffix = "\"}}";
            int padLen = 6144 - prefix.length() - suffix.length();
            String exact = prefix + "a".repeat(padLen) + suffix;
            String tooLong = prefix + "a".repeat(padLen + 1) + suffix;
            client.commitAll(exact, false, false, false);
            assertTrue(dev.commits.get() == 1, "6144-byte payload must be sent");
            expectIae(() -> client.commitAll(tooLong, false, false, false), "6145-byte payload");
            assertTrue(dev.commits.get() == 1, "6145-byte payload must not reach /api/commit_all");

            // _nosave and _reboot flags must be sent when requested and omitted otherwise.
            client.commitAll("{\"sys\":{\"name\":\"x\"}}", false, true, false);
            assertTrue("1".equals(dev.lastCommitForm.get("_nosave"))
                && !dev.lastCommitForm.containsKey("_reboot")
                && !dev.lastCommitForm.containsKey("_dry"), "expected only _nosave=1: " + dev.lastCommitForm);
            client.commitAll("{\"sys\":{\"name\":\"x\"}}", false, false, true);
            assertTrue("1".equals(dev.lastCommitForm.get("_reboot"))
                && !dev.lastCommitForm.containsKey("_nosave")
                && !dev.lastCommitForm.containsKey("_dry"), "expected only _reboot=1: " + dev.lastCommitForm);
            client.commitAll("{\"sys\":{\"name\":\"x\"}}", false, true, true);
            assertTrue("1".equals(dev.lastCommitForm.get("_nosave"))
                && "1".equals(dev.lastCommitForm.get("_reboot")), "expected both _nosave=1 and _reboot=1");
        }
    }

    private static void testChangePasswordAdoptsOnlyExactUsernameMatch() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            client.getStatus();
            int loginsBefore = dev.logins.get();

            // Different case must NOT adopt the password or drop the token.
            client.changePassword("SERVER", "Server1234", "OtherPass1");
            client.getStatus();
            assertTrue(dev.logins.get() == loginsBefore, "changePassword with different case must keep session");

            // Exact match adopts the new password and drops the token.
            client.changePassword("server", "Server1234", "NewPass2");
            client.getStatus();
            assertTrue(dev.logins.get() == loginsBefore + 1, "changePassword on own account must drop token");
            assertTrue(dev.lastLoginPass.equals(SimutClient.sha256Latin1Hex("NewPass2")),
                "next login must use new password hash, got " + dev.lastLoginPass);
        }
    }

    private static void testRenameSensorsLiveRetriesOn429() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            dev.script("/api/calib", 429, "{\"error\":\"Rate limited\"}", "1");
            dev.script("/api/calib", 200, "{\"ok\":true}", null);
            client.renameSensorsLive(Map.of(0, "Probe 1"));
            assertTrue(dev.calibs.get() == 2, "renameSensorsLive must retry 429 once, calibs=" + dev.calibs.get());
        }
    }

    private static void testUpdateUserPermissionsDryRunToleratesUsersPin() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 200,
                "{\"status\":\"dry\",\"reboot\":false,\"applied\":[\"users\"],\"rejected\":[\"users.pin\"]}", null);
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"users\"],\"rejected\":[\"users.pin\"],"
                    + "\"creds\":[{\"u\":\"ana\",\"p\":\"TempPin1\"}]}", null);
            CreatedUser created = client.updateUserPermissions(3, "ana", SimutPermissions.PANEL_OPERATOR, "1234");
            assertTrue(created.username().equals("ana") && created.pinRejected(),
                "users.pin in dry run must proceed to live commit and report pinRejected=true: " + created);
            assertTrue(dev.commits.get() == 2, "expected dry run + live commit, got " + dev.commits.get());
        }
    }

    private static void testClearUserPinAndUpdateAlarmsThrowOnRejected() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[],\"rejected\":[\"users.id\"]}", null);
            try {
                client.clearUserPin(2);
                throw new AssertionError("clearUserPin must throw SimutRejectedException when rejected");
            } catch (SimutRejectedException expected) {
                assertTrue(expected.getRejectedFields().equals(List.of("users.id")), "rejected=" + expected.getRejectedFields());
            }

            dev.script("/api/commit_all", 200,
                "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"alarms\"],\"rejected\":[\"maint\"]}", null);
            try {
                client.updateAlarms(List.of(AlarmLimitsUpdate.forSlot(0).maintSeconds(60).build()));
                throw new AssertionError("updateAlarms must throw SimutRejectedException when rejected");
            } catch (SimutRejectedException expected) {
                assertTrue(expected.getRejectedFields().equals(List.of("maint")), "rejected=" + expected.getRejectedFields());
            }
        }
    }

    private static void testLoginRejectsMissingCookieAndLockedLoginInit() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script("/api/login", 200, "{\"ok\":true,\"redirect\":\"/\"}", null);
            Throwable noCookie = capture(client::login);
            assertTrue(noCookie instanceof SimutException && noCookie.getMessage().contains("SIMUTSESS"),
                "login without SIMUTSESS cookie must fail, got " + noCookie);

            int loginsBefore = dev.logins.get();
            dev.script("/api/login_init", 200, "{\"nonce\":\"n0\",\"locked\":true,\"lockSec\":15}", null);
            Throwable locked = capture(client::login);
            assertTrue(locked instanceof SimutAuthException auth && auth.getStatusCode() == 403 && auth.getLockSec() == 15,
                "locked login_init must throw SimutAuthException(403, lockSec=15), got " + locked);
            assertTrue(dev.logins.get() == loginsBefore, "locked login_init must not send password hash to /api/login");
        }
    }

    private static void testBusyRetriesRespectExactMaxBusyRetries() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(1))) {
            client.login();
            dev.script("/api/commit_all", 503, DISPLAY_IN_USE, "1");
            dev.script("/api/commit_all", 503, DISPLAY_IN_USE, "1");
            dev.script("/api/commit_all", 200, "{\"status\":\"ok\",\"reboot\":false,\"applied\":[\"sys\"]}", null);
            Throwable err = capture(() -> client.commitAll("{\"sys\":{\"name\":\"x\"}}", false, false, false));
            assertTrue(err instanceof SimutBusyException, "expected SimutBusyException, got " + err);
            assertTrue(dev.commits.get() == 2,
                "maxBusyRetries=1 must make 1 initial + 1 retry = 2 attempts, got " + dev.commits.get());
        }
    }

    private static void testDefaultCalibrationGuards() throws Exception {
        String path = "/api/calib";
        String response = """
            {"ntp":false,"calibVersion":12,"picoUID":"SIMU1","sensors":[
             {"slot":1,"gpio":2,"hwId":"T1","name":"T","rom":"","blocked":true,"channels":[]}]}
            """;
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(0))) {
            dev.script(path, 200, response, null);
            assertTrue(capture(() -> client.enableDefaultCalibration(2)) instanceof IllegalArgumentException,
                "Refuse inactive slot");
            dev.script(path, 200, response.replace("true", "false"), null);
            assertTrue(capture(() -> client.enableDefaultCalibration(1)) instanceof SimutException,
                "Do not rewrite an enrolled sensor");
            assertTrue(dev.received(path).size() == 2 && dev.received(path).stream().allMatch(r -> r.body().isEmpty()),
                "Neither refusal must write calibration");
            dev.script(path, 200, response, null);
            dev.script(path, 200, """
                {"ok":true,"version":13}
                """, null);
            assertTrue(client.enableDefaultCalibration(1) == 13, "Read the acknowledged version");
            var sent = SimutJson.parseObject(dev.received(path).get(3).body());
            assertTrue(sent.equals(Map.of("sensors", List.of(Map.of("slot", 1L, "default", true)))),
                "Default must not send a rename, points or references");
        }
    }

    private static void testSensorDetailMcuTempAndTelSyncLowRssi() throws Exception {
        try (FakeDevice dev = new FakeDevice(); SimutClient client = new SimutClient(dev.config(3))) {
            // getStatus parses sys.mcut when present and leaves it null when absent.
            dev.statusBody = "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\",\"ntp\":1,\"mcut\":36.4},\"sensors\":[]}";
            assertTrue(Double.valueOf(36.4).equals(client.getStatus().mcuTempC()), "sys.mcut must be parsed");
            dev.statusBody = "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\",\"ntp\":1},\"sensors\":[]}";
            assertTrue(client.getStatus().mcuTempC() == null, "absent sys.mcut must yield null");

            // Full SensorDetail with calibration points and null val/raw channel.
            String detailJson = "{\"slot\":0,\"name\":\"Câmara 1\",\"id\":\"STM0009\",\"type\":\"DS18B20\","
                + "\"rom\":\"28FF641E8016034A\",\"pe\":1790164800,\"ds_res\":12,\"i2c\":\"\","
                + "\"pins\":[{\"l\":\"1-Wire\",\"g\":0}],\"err\":0,\"mis\":0,\"tot\":42,\"cerr\":0,\"cok\":42,"
                + "\"buf\":10,\"win\":10,\"int_ms\":2000,\"samp_ms\":2000,\"hist_min\":1,\"age_ms\":250,\"al\":1,"
                + "\"ch\":[{\"k\":\"temp\",\"i18n\":\"ch_temp\",\"u\":\"°C\",\"dec\":2,\"val\":4.25,\"raw\":4.25,"
                + "\"min\":2.0,\"max\":8.0,\"off\":0.5,\"cm\":\"lin\",\"pts\":[[20.0,20.5]]},"
                + "{\"k\":\"hum\",\"i18n\":\"ch_hum\",\"u\":\"%\",\"dec\":1,\"val\":null,\"raw\":null,"
                + "\"min\":20.0,\"max\":80.0,\"off\":0.0,\"cm\":\"none\",\"pts\":[]}]}";
            dev.script("/api/status", 200, detailJson, null);
            SensorDetail detail = client.getSensorDetail(0);
            assertTrue(detail.slot() == 0 && detail.totalReadings() == 42L && detail.alarmsActive()
                && detail.pins().size() == 1 && detail.channels().size() == 2
                && Double.valueOf(4.25).equals(detail.channels().get(0).value())
                && detail.channels().get(0).points().get(0).reference() == 20.5
                && detail.channels().get(1).value() == null && detail.channels().get(1).rawValue() == null,
                "SensorDetail parsing mismatch: " + detail);

            assertTrue(!detail.calibrationBlocked(), "Legacy detail omits cb");
            dev.script("/api/status", 200, detailJson.replace("\"err\":0", "\"err\":0,\"cb\":2"), null);
            expectMalformed(() -> client.getSensorDetail(0), "invalid calibration flag");
            dev.script("/api/calib", 200, """
                {"ntp":false,"calibVersion":123,"picoUID":"SIMU1","sensors":[
                 {"slot":1,"gpio":2,"hwId":"T1","name":"T","rom":"","blocked":1,"channels":[]}]}
                """, null);
            expectMalformed(client::getCalibration, "numeric blocked in calibration");
            assertTrue(capture(() -> client.enableDefaultCalibration(16)) instanceof IllegalArgumentException,
                "Invalid slot must fail locally");

            // 404 inactive slot surfaces as SimutApiException(404).
            dev.script("/api/status", 404, "{\"error\":\"Sensor not active\"}", null);
            Throwable notFound = capture(() -> client.getSensorDetail(15));
            assertTrue(notFound instanceof SimutApiException api && api.getStatusCode() == 404,
                "expected 404 SimutApiException, got " + notFound);

            // Legacy firmware that ignores ?sensor= and sends StatusResponse fails clearly.
            dev.statusBody = "{\"sys\":{\"uid\":\"SIMU1\",\"cfg\":\"0A1B2C3D\",\"ntp\":1},\"sensors\":[]}";
            Throwable legacy = capture(() -> client.getSensorDetail(0));
            assertTrue(legacy instanceof SimutException && legacy.getMessage().contains("v3.2.5-pro"),
                "expected clear firmware-version SimutException, got " + legacy);

            // Malformed pts entry fails instead of silently skipping.
            dev.script("/api/status", 200, detailJson.replace("[[20.0,20.5]]", "[[20.0]]"), null);
            expectMalformed(() -> client.getSensorDetail(0), "calibration point with length 1");

            dev.script("/api/status", 200, detailJson.replace("[[20.0,20.5]]", "[[null,20.5]]"), null);
            expectMalformed(() -> client.getSensorDetail(0), "null raw point must not become a zero");
            dev.script("/api/status", 200, detailJson.replace("[[20.0,20.5]]", "null"), null);
            expectMalformed(() -> client.getSensorDetail(0), "null point list must not become an empty curve");

            // triggerTelemetrySync: 200 succeeds, 503 low_rssi without Retry-After fails immediately (1 attempt, no retry).
            client.triggerTelemetrySync();
            assertTrue(dev.telSyncCalls.get() == 1, "expected 1 tel_sync call");
            dev.script("/api/action", 503, "{\"ok\":false,\"error\":\"low_rssi\",\"rssi\":-92,\"min\":-88}", null);
            Throwable lowRssi = capture(() -> {
                client.triggerTelemetrySync();
                return null;
            });
            assertTrue(lowRssi instanceof SimutApiException api && api.getStatusCode() == 503
                && api.getResponseBody().contains("low_rssi"),
                "expected SimutApiException(503 low_rssi), got " + lowRssi);
            assertTrue(dev.telSyncCalls.get() == 2,
                "503 low_rssi without Retry-After must not be retried, calls=" + dev.telSyncCalls.get());
        }
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
