package io.github.angelointj.simut;

import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Hardware bench checks for the 2026-12-09 review: the firmware premises behind the SDK fixes, measured on a real
 * board, and the fixes themselves against it. Runs after {@link SimutBenchVerificationTest} (which creates the
 * {@code server} account). Environment: SIMUT_BENCH_URL, SIMUT_BENCH_UID, SIMUT_BENCH_SERVER_PASS and
 * SIMUT_BENCH_ADMIN_PASS (the admin password after the forced change). Never prints secrets.
 *
 * <p>What it changes on the board: the accounts it creates (and deletes), and the maintenance window of the first
 * active sensor (set to 30 days, then back to 0, which also clears a window set before the run). Restore the flash
 * backup after a bench session.
 */
public final class SimutBenchReviewTest {
    private static final Duration REQ = Duration.ofSeconds(15);
    /** Checks that passed without the race ever hitting an SDK call: they prove nothing about the resend. */
    private static final List<String> NOT_EXERCISED = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        URI base = URI.create(requireEnv("SIMUT_BENCH_URL"));
        String uid = requireEnv("SIMUT_BENCH_UID");
        String serverPass = requireEnv("SIMUT_BENCH_SERVER_PASS");
        String adminPass = requireEnv("SIMUT_BENCH_ADMIN_PASS");
        SimutConfig srvCfg = new SimutConfig(base, "server", serverPass, REQ, 4, Duration.ofSeconds(2), Duration.ofSeconds(60));
        SimutConfig admCfg = new SimutConfig(base, "admin", adminPass, REQ, 4, Duration.ofSeconds(2), Duration.ofSeconds(60));

        try (SimutClient srv = new SimutClient(srvCfg)) {
            checkUsersActionsBracketPremise(srv);
            checkMaintClampPremise(srv);
            checkForcedChangeBarrier(base, srv);
            checkDryRunKeepsSession(srv, admCfg);
        }
        checkKeepAliveBoundaryResend(base, adminPass, srvCfg);
        checkClosedClientAndRegistryReplacement(srvCfg, uid);
        System.out.println(NOT_EXERCISED.isEmpty() ? "ALL REVIEW BENCH CHECKS PASSED."
            : "ALL REVIEW BENCH CHECKS PASSED; NOT EXERCISED (nothing proven about the resend there): " + NOT_EXERCISED);
    }

    /** Premise of validateUserName: a ']' in the add that follows a del drops the add and loses the account. */
    private static void checkUsersActionsBracketPremise(SimutClient srv) {
        srv.createUser("brk1", SimutPermissions.PANEL_OPERATOR, null);
        int id = idOf(srv, "brk1");
        List<String> before = srv.listUsers().stream().map(SimutUser::name).sorted().toList();
        String payload = "{\"users\":{\"actions\":[{\"type\":\"del\",\"id\":" + id + "},"
            + "{\"type\":\"add\",\"name\":\"a]b\",\"perms\":" + SimutPermissions.PANEL_OPERATOR + "}]}}";
        CommitResult dry = srv.commitAll(payload, true, false, false);
        assertTrue(dry.rejected().isEmpty(), "Premise: the dry run does not see the dropped add, rejected=" + dry.rejected());
        CommitResult live = srv.commitAll(payload, false, false, false);
        List<String> after = srv.listUsers().stream().map(SimutUser::name).sorted().toList();
        List<String> expected = before.stream().filter(n -> !n.equals("brk1")).toList();
        assertTrue(live.creds().isEmpty() && live.rejected().isEmpty() && after.equals(expected),
            "Premise: del ran, add vanished without rejected (creds=" + live.creds().size() + ", rejected=" + live.rejected()
                + ", users before=" + before + ", after=" + after + ")");
        expectIae(() -> srv.updateUserPermissions(id, "a]b", SimutPermissions.PANEL_OPERATOR, null), "SDK must refuse ']'");
        System.out.println("REVIEW 1 OK: firmware drops the add after a ']' (account lost, dry run blind); SDK refuses the name");
    }

    /** Premise of the maint range check: above MAINT_MAX_SEC the firmware clamps, APPLIES and reports rejected. */
    private static void checkMaintClampPremise(SimutClient srv) {
        SimutSensor s = srv.listSensors().stream().filter(SimutSensor::active).findFirst().orElseThrow();
        int over = SimutClient.MAINT_MAX_SEC + 7200;
        CommitResult res;
        int remaining;
        try {
            res = srv.commitAll("{\"alarms\":{\"sensors\":[{\"idx\":" + s.slot() + ",\"maint\":" + over + "}]}}",
                false, false, false);
            remaining = srv.listSensors().get(s.slot()).maintRemainingSec();
        } finally {
            srv.setMaintenance(s.slot(), 0); // a failure here must not leave the sensor's alarms silenced for 30 days
        }
        assertTrue("ok".equals(res.status()) && res.rejected().contains("maint")
                && remaining > SimutClient.MAINT_MAX_SEC - 120 && remaining <= SimutClient.MAINT_MAX_SEC,
            "Premise: clamped to 30 days, applied and rejected (status=" + res.status() + ", rejected=" + res.rejected()
                + ", remaining=" + remaining + ")");
        expectIae(() -> srv.setMaintenance(s.slot(), over), "SDK must refuse maint above MAINT_MAX_SEC");
        System.out.println("REVIEW 2 OK: firmware clamps maint to 30 days (" + remaining
            + " s left when read back), applies it and lists it rejected; SDK refuses it");
    }

    /** The simulator's 409 barrier, checked on the board: a temporary-password session gets 409 but /api/perms. */
    private static void checkForcedChangeBarrier(URI base, SimutClient srv) throws Exception {
        CreatedUser tmp = srv.createUser("tmp409", SimutPermissions.PANEL_OPERATOR, null);
        HttpClient raw = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        String token = rawLogin(raw, base, "tmp409", tmp.temporaryPassword());
        HttpResponse<String> status = raw.send(get(base, "/api/status", token), HttpResponse.BodyHandlers.ofString());
        HttpResponse<String> perms = raw.send(get(base, "/api/perms", token), HttpResponse.BodyHandlers.ofString());
        srv.deleteUser(idOf(srv, "tmp409"));
        assertTrue(status.statusCode() == 409 && status.body().contains("/api/force_chpass"),
            "Temporary-password session must get 409 on /api/status, got " + status.statusCode());
        assertTrue(perms.statusCode() == 200, "/api/perms stays open during a forced change, got " + perms.statusCode());
        String conn = status.headers().firstValue("Connection").orElse("");
        assertTrue("keep-alive".equalsIgnoreCase(conn), "The board keeps connections alive, Connection=" + conn);
        System.out.println("REVIEW 3 OK: 409 on /api/status and 200 on /api/perms for a temporary password; Connection: keep-alive");
    }

    /** A dry run answering reboot:true must not cost a relogin (~645 ms of password hashing on an RP2040). */
    private static void checkDryRunKeepsSession(SimutClient srv, SimutConfig admCfg) {
        srv.getStatus(); // session warm
        long withLogin;
        try (SimutClient admin = new SimutClient(admCfg)) {
            long t0 = System.nanoTime();
            admin.getStatus(); // control: first call of a fresh client includes the login
            withLogin = (System.nanoTime() - t0) / 1_000_000;
        }
        String name = srv.getStatus().name();
        CommitResult dry = srv.commitAll("{\"sys\":{\"name\":\"" + name + "X\"}}", true, false, false);
        assertTrue("dry".equals(dry.status()) && dry.reboot(), "Dry run of a name change must answer reboot:true, got " + dry);
        long t0 = System.nanoTime();
        srv.getStatus();
        long afterDry = (System.nanoTime() - t0) / 1_000_000;
        assertTrue(afterDry * 2 < withLogin, "Call after a dry run must not relogin: " + afterDry + " ms vs " + withLogin
            + " ms for a call that logs in");
        assertTrue(name.equals(srv.getStatus().name()), "A dry run must not rename the board");
        System.out.println("REVIEW 4 OK: after a dry run with reboot:true the next call took " + afterDry
            + " ms (a call with login took " + withLogin + " ms)");
    }

    /**
     * Keep-alive boundary on the board. (a) Idle drop: POSTs spaced around the instant the board closes an idle
     * connection, measured first (BenchKeepAlive), plain HttpClient against the SDK's public path with its resends
     * counted. (b) The 30 ms drop while another client is waiting: a second client polls the board and POSTs are spaced
     * 60 ms, plain against the SDK's resend helper, its resends counted too.
     */
    private static void checkKeepAliveBoundaryResend(URI base, String adminPass, SimutConfig srvCfg) throws Exception {
        HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(REQ).build();
        String token = rawLogin(http, base, "admin", adminPass);
        HttpRequest post = HttpRequest.newBuilder(base.resolve("/api/commit_all"))
            .timeout(REQ)
            .header("Authorization", "Bearer " + token)
            .header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString("_dry=1&_payload="
                + URLEncoder.encode("{\"alarms\":{\"sensors\":[]}}", StandardCharsets.UTF_8)))
            .build();
        long close = BenchKeepAlive.measureIdleCloseMs(base, null);
        BenchKeepAlive.CountingClient counted = new BenchKeepAlive.CountingClient(http);
        BenchKeepAlive.Result idle;
        try (SimutClient sdk = new SimutClient(srvCfg, counted)) {
            idle = BenchKeepAlive.sweep(http, post, counted,
                () -> sdk.commitAll("{\"alarms\":{\"sensors\":[]}}", true, false, false), close);
        }
        System.out.println("REVIEW 5a " + verdict(idle.exercised(), "5a") + " idle boundary: " + idle.describe());

        AtomicBoolean stop = new AtomicBoolean();
        AtomicInteger pollerErrors = new AtomicInteger();
        Thread poller = new Thread(() -> {
            HttpClient other = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
            while (!stop.get()) {
                try {
                    other.send(get(base, "/api/login_init", null), HttpResponse.BodyHandlers.discarding());
                    Thread.sleep(40);
                } catch (IOException e) {
                    pollerErrors.incrementAndGet();
                } catch (InterruptedException e) {
                    return;
                }
            }
        }, "second-client");
        poller.setDaemon(true);
        poller.start();
        BenchKeepAlive.CountingClient busyCounted = new BenchKeepAlive.CountingClient(http);
        int[] busy = new int[5]; // plain ok, plain failed, sdk ok, sdk failed, sdk resends
        try {
            for (int i = 0; i < 40; i++) {
                busy[BenchKeepAlive.plainSend(http, post) ? 0 : 1]++;
                Thread.sleep(60);
                int before = busyCounted.sends.get();
                busy[trySdkOnce(busyCounted, post) ? 2 : 3]++;
                busy[4] += Math.max(0, busyCounted.sends.get() - before - 1);
                Thread.sleep(60);
            }
        } finally {
            stop.set(true);
            poller.join(5000);
        }
        System.out.println("REVIEW 5b " + verdict(busy[4] > 0, "5b") + " with a second client polling (60 ms gaps): plain "
            + busy[0] + " ok / " + busy[1] + " failed; SDK " + busy[2] + " ok / " + busy[3] + " failed, resent " + busy[4]
            + " times; second client errors " + pollerErrors.get());
        assertTrue(idle.sdkFailed() == 0 && busy[3] == 0, "The SDK path must never fail at the keep-alive boundary");
        rawLogout(http, base, token);
    }

    private static boolean trySdkOnce(HttpClient http, HttpRequest post) throws InterruptedException {
        try {
            HttpResponse<String> resp = SimutClient.sendOnceMoreIfClosedUnanswered(http, post);
            if (resp.statusCode() != 200) {
                throw new AssertionError("Dry-run POST answered HTTP " + resp.statusCode() + ": " + resp.body());
            }
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    /** "OK" when the race hit an SDK call; otherwise the check is listed as not exercised. */
    private static String verdict(boolean exercised, String check) {
        if (exercised) {
            return "OK";
        }
        NOT_EXERCISED.add(check);
        return "NOT EXERCISED";
    }

    /** close() is final on the real device, and a replaced registry client never hands back the old future. */
    private static void checkClosedClientAndRegistryReplacement(SimutConfig srvCfg, String uid) throws Exception {
        SimutClient c = new SimutClient(srvCfg);
        c.getStatus();
        c.close();
        long t0 = System.nanoTime();
        boolean refused = false;
        try {
            c.getStatus();
        } catch (SimutException ex) {
            refused = ex.getMessage().contains("closed");
        }
        long ms = (System.nanoTime() - t0) / 1_000_000;
        assertTrue(refused && ms < 100, "A closed client must refuse at once (" + ms + " ms), without a new login");

        try (SimutClientRegistry reg = new SimutClientRegistry()) {
            reg.register(uid, srvCfg);
            CountDownLatch inCallback = new CountDownLatch(1);
            CountDownLatch release = new CountDownLatch(1);
            CompletableFuture<Boolean> oldSync = reg.syncIfConfigChangedAsync(uid, "BENCH001", "OLD00000", snap -> {
                inCallback.countDown();
                try {
                    release.await(30, TimeUnit.SECONDS);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                }
            });
            assertTrue(inCallback.await(30, TimeUnit.SECONDS), "First sync must reach the callback");
            reg.register(uid, srvCfg);
            CompletableFuture<DeviceSnapshot> seen = new CompletableFuture<>();
            CompletableFuture<Boolean> newSync = reg.syncIfConfigChangedAsync(uid, "BENCH002", "BENCH001", seen::complete);
            assertTrue(newSync != oldSync, "After register() a sync must not share the replaced client's future");
            assertTrue(newSync.get(30, TimeUnit.SECONDS) && uid.equals(seen.get().status().uid()),
                "The new client's sync must fetch the board");
            release.countDown();
            oldSync.get(30, TimeUnit.SECONDS);
        }
        System.out.println("REVIEW 6 OK: closed client refused in " + ms + " ms; registry replacement started a new sync on the board");
    }

    private static String rawLogin(HttpClient http, URI base, String user, String password) throws Exception {
        HttpResponse<String> init = http.send(get(base, "/api/login_init", null), HttpResponse.BodyHandlers.ofString());
        String nonce = String.valueOf(SimutJson.parseObject(init.body()).get("nonce"));
        String form = "user=" + URLEncoder.encode(user, StandardCharsets.UTF_8)
            + "&pass=" + SimutClient.sha256Latin1Hex(password) + "&nonce=" + nonce;
        HttpResponse<String> resp = http.send(HttpRequest.newBuilder(base.resolve("/api/login"))
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
        for (String cookie : resp.headers().allValues("Set-Cookie")) {
            for (String part : cookie.split(";")) {
                if (part.trim().startsWith("SIMUTSESS=")) {
                    return part.trim().substring("SIMUTSESS=".length());
                }
            }
        }
        throw new AssertionError("Raw login of " + user + " failed: HTTP " + resp.statusCode());
    }

    private static void rawLogout(HttpClient http, URI base, String token) throws Exception {
        http.send(get(base, "/logout", token), HttpResponse.BodyHandlers.discarding());
    }

    private static HttpRequest get(URI base, String path, String token) {
        HttpRequest.Builder b = HttpRequest.newBuilder(base.resolve(path)).timeout(REQ).GET();
        if (token != null) {
            b.header("Authorization", "Bearer " + token);
        }
        return b.build();
    }

    private static int idOf(SimutClient srv, String name) {
        return srv.listUsers().stream().filter(u -> u.name().equals(name)).findFirst().orElseThrow().id();
    }

    private static void expectIae(Runnable r, String what) {
        try {
            r.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError(what);
    }

    private static String requireEnv(String key) {
        String v = System.getenv(key);
        if (v == null || v.isEmpty()) {
            throw new IllegalStateException("Missing required env var: " + key);
        }
        return v;
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
