package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.model.SimutConfig;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Hardware bench check of the 503 that IS busy. While the panel is in use (a touch accepted in the last 5 s,
 * TOUCH_PRIORITY_MS in AppManager.h), POST /api/commit_all answers 503 "Display in use. Retry shortly." with
 * Retry-After: 5 (WebManager_Core.cpp, rejectIfTouchPriority), before it even reads {@code _dry}. The SDK must wait
 * as long as the board says and try again, and give up with {@link SimutBusyException} when it runs out of retries.
 *
 * <p>The touch comes from POST /api/touch (PERM_SYS_CONFIG, compiled with SIMUT_DISPLAY_TFT), the firmware's bench
 * route: it goes through the same touch handler as a finger and skips only the pressure check. A tap at
 * ({@value #TAP_X}, {@value #TAP_Y}) lands on the dashboard's upper card, left of its min/max button, which accepts it
 * (actTopCardPress). Pulling the XPT2046 IRQ line (GP20) low from outside would not do: a sample without pressure is
 * discarded (DisplayManager_Touch.cpp), so no touch is accepted and no 503 follows.
 *
 * <p>Environment: SIMUT_BENCH_URL (http or https), SIMUT_BENCH_ADMIN_PASS (the account that taps),
 * SIMUT_BENCH_SERVER_PASS (the SDK's account) and, for https, SIMUT_BENCH_CERT. Every commit is a dry run; the board
 * changes only as far as a tap on its dashboard changes it. Never prints secrets.
 */
public final class SimutBenchTouchTest {
    static final int TAP_X = 120;
    static final int TAP_Y = 70;
    private static final Duration REQ = Duration.ofSeconds(20);
    private static final String DRY = "{\"alarms\":{\"sensors\":[]}}";

    public static void main(String[] args) throws Exception {
        URI base = URI.create(requireEnv("SIMUT_BENCH_URL"));
        String adminPass = requireEnv("SIMUT_BENCH_ADMIN_PASS");
        String serverPass = requireEnv("SIMUT_BENCH_SERVER_PASS");
        HttpClient.Builder hb = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(REQ);
        if ("https".equals(base.getScheme())) {
            hb.sslContext(SimutBenchHttpsTest.pinnedContext(Path.of(requireEnv("SIMUT_BENCH_CERT"))));
        }
        HttpClient http = hb.build();
        String admin = rawLogin(http, base, "admin", adminPass);
        try {
            checkPremise(http, base, admin);
            checkSdkWaitsAndRetries(http, base, admin, serverPass);
            checkSdkGivesUpWhileTouched(http, base, admin, serverPass);
        } finally {
            http.send(get(base, "/logout").header("Authorization", "Bearer " + admin).build(),
                HttpResponse.BodyHandlers.discarding());
        }
        System.out.println("ALL TOUCH BENCH CHECKS PASSED.");
    }

    /** The premise, read raw: a tap turns a dry commit into 503 + Retry-After 5, and it passes once the window ends. */
    private static void checkPremise(HttpClient http, URI base, String admin) throws Exception {
        // Precondition: nobody is touching the panel. A tap from an earlier run (or a finger) keeps the window open for
        // up to 5 s, so watch for it to close instead of failing on it.
        waitForStatus(http, base, admin, 200, Duration.ofSeconds(8));
        long t0 = System.nanoTime();
        tap(http, base, admin);
        HttpResponse<String> busy = waitForStatus(http, base, admin, 503, Duration.ofSeconds(2));
        long busyMs = (System.nanoTime() - t0) / 1_000_000;
        assertTrue(busy.body().contains("Display in use"), "Premise: the 503 is Display in use, got " + busy.body());
        String retryAfter = busy.headers().firstValue("Retry-After").orElse("");
        assertTrue("5".equals(retryAfter), "Premise: Retry-After: 5, got '" + retryAfter + "'");
        waitForStatus(http, base, admin, 200, Duration.ofSeconds(8));
        long freeMs = (System.nanoTime() - t0) / 1_000_000;
        assertTrue(freeMs >= 4_000 && freeMs <= 7_000, "Premise: the window lasts about 5 s, it took " + freeMs + " ms");
        System.out.println("TOUCH 1 OK: a tap made the dry commit answer 503 Display in use with Retry-After: 5 within "
            + busyMs + " ms, and 200 again " + freeMs + " ms after the tap");
    }

    /** With retries left, the SDK waits the Retry-After and the next attempt passes: exactly one 503, then 200. */
    private static void checkSdkWaitsAndRetries(HttpClient http, URI base, String admin, String serverPass) throws Exception {
        BenchKeepAlive.CountingClient counted = new BenchKeepAlive.CountingClient(http);
        try (SimutClient sdk = new SimutClient(config(base, serverPass, 3), counted)) {
            sdk.commitAll(DRY, true, false, false); // logged in, connection warm
            tap(http, base, admin);
            waitForStatus(http, base, admin, 503, Duration.ofSeconds(2));
            counted.statuses.clear();
            int sendsBefore = counted.sends.get();
            long t0 = System.nanoTime();
            sdk.commitAll(DRY, true, false, false);
            long ms = (System.nanoTime() - t0) / 1_000_000;
            List<Integer> seen = new ArrayList<>(counted.statuses);
            int resends = counted.sends.get() - sendsBefore - seen.size();
            assertTrue(seen.equals(List.of(503, 200)), "SDK: one 503, then 200 after waiting; answers were " + seen);
            assertTrue(ms >= 4_500, "SDK: the retry must wait the Retry-After (5 s), it came after " + ms + " ms");
            System.out.println("TOUCH 2 OK: with 3 retries the SDK got 503, waited, and the next attempt answered 200 after "
                + ms + " ms (answers " + seen + ", keep-alive resends " + resends + ")");
        }
    }

    /**
     * Someone keeps touching: a tap every 3 s keeps the window open longer than two retries of 5 s, so the SDK must give
     * up with SimutBusyException and the board's Retry-After. With no retries it gives up at once.
     */
    private static void checkSdkGivesUpWhileTouched(HttpClient http, URI base, String admin, String serverPass)
        throws Exception {
        try (SimutClient none = new SimutClient(config(base, serverPass, 0), http)) {
            none.commitAll(DRY, true, false, false);
            tap(http, base, admin);
            waitForStatus(http, base, admin, 503, Duration.ofSeconds(2));
            long t0 = System.nanoTime();
            SimutBusyException busy = expectBusy(() -> none.commitAll(DRY, true, false, false));
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(busy.getRetryAfterSec() == 5 && ms < 2_000,
                "No retries: SimutBusyException at once with retryAfter 5; got " + busy.getRetryAfterSec() + " after " + ms + " ms");
            System.out.println("TOUCH 3a OK: with no retries the SDK gave up in " + ms + " ms with SimutBusyException(retryAfter=5)");
        }
        waitForStatus(http, base, admin, 200, Duration.ofSeconds(8));

        AtomicBoolean stop = new AtomicBoolean();
        AtomicInteger taps = new AtomicInteger();
        AtomicInteger tapErrors = new AtomicInteger();
        Thread finger = new Thread(() -> {
            while (!stop.get()) {
                try {
                    tap(http, base, admin);
                    taps.incrementAndGet();
                    Thread.sleep(3_000);
                } catch (IOException | AssertionError e) {
                    tapErrors.incrementAndGet();
                } catch (InterruptedException e) {
                    return;
                }
            }
        }, "finger");
        BenchKeepAlive.CountingClient counted = new BenchKeepAlive.CountingClient(http);
        try (SimutClient two = new SimutClient(config(base, serverPass, 2), counted)) {
            two.commitAll(DRY, true, false, false);
            finger.setDaemon(true);
            finger.start();
            waitForStatus(http, base, admin, 503, Duration.ofSeconds(2));
            counted.statuses.clear();
            long t0 = System.nanoTime();
            SimutBusyException busy = expectBusy(() -> two.commitAll(DRY, true, false, false));
            long ms = (System.nanoTime() - t0) / 1_000_000;
            List<Integer> seen = new ArrayList<>(counted.statuses);
            assertTrue(seen.equals(List.of(503, 503, 503)), "Two retries: three 503 answers, got " + seen);
            assertTrue(busy.getRetryAfterSec() == 5 && ms >= 9_000,
                "Two retries: gives up after two waits of 5 s with retryAfter 5; got " + busy.getRetryAfterSec() + " after " + ms + " ms");
            System.out.println("TOUCH 3b OK: with a tap every 3 s and 2 retries the SDK gave up after " + ms
                + " ms with SimutBusyException(retryAfter=5) (answers " + seen + ")");
        } finally {
            stop.set(true);
            finger.interrupt();
            finger.join(5_000);
        }
        assertTrue(tapErrors.get() == 0, "The finger thread failed " + tapErrors.get() + " of its taps");
        waitForStatus(http, base, admin, 200, Duration.ofSeconds(8));
    }

    private static void tap(HttpClient http, URI base, String admin) throws IOException, InterruptedException {
        HttpResponse<String> r = http.send(HttpRequest.newBuilder(base.resolve("/api/touch"))
            .timeout(REQ)
            .header("Authorization", "Bearer " + admin)
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(HttpRequest.BodyPublishers.ofString("x=" + TAP_X + "&y=" + TAP_Y))
            .build(), HttpResponse.BodyHandlers.ofString());
        assertTrue(r.statusCode() == 200 && r.body().contains("\"ok\":true"), "POST /api/touch answered " + r.statusCode() + ": " + r.body());
    }

    private static HttpResponse<String> dryCommit(HttpClient http, URI base, String admin) throws IOException, InterruptedException {
        return http.send(HttpRequest.newBuilder(base.resolve("/api/commit_all"))
            .timeout(REQ)
            .header("Authorization", "Bearer " + admin)
            .header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString("_dry=1&_payload=" + URLEncoder.encode(DRY, StandardCharsets.UTF_8)))
            .build(), HttpResponse.BodyHandlers.ofString());
    }

    /** Watches dry commits until the board answers {@code status}: the tap is taken by Core 1, not by the request. */
    private static HttpResponse<String> waitForStatus(HttpClient http, URI base, String admin, int status, Duration within)
        throws IOException, InterruptedException {
        long deadline = System.nanoTime() + within.toNanos();
        while (true) {
            HttpResponse<String> r = dryCommit(http, base, admin);
            if (r.statusCode() == status) {
                return r;
            }
            assertTrue(r.statusCode() == 200 || r.statusCode() == 503, "Dry commit answered " + r.statusCode() + ": " + r.body());
            assertTrue(System.nanoTime() < deadline, "The board did not answer " + status + " within " + within.toMillis() + " ms");
            Thread.sleep(50);
        }
    }

    private static SimutConfig config(URI base, String serverPass, int busyRetries) {
        return new SimutConfig(base, "server", serverPass, REQ, busyRetries, Duration.ofSeconds(2), Duration.ofSeconds(60));
    }

    private static SimutBusyException expectBusy(Runnable call) {
        try {
            call.run();
        } catch (SimutBusyException expected) {
            return expected;
        }
        throw new AssertionError("Expected SimutBusyException while the panel is in use");
    }

    private static String rawLogin(HttpClient http, URI base, String user, String password) throws Exception {
        HttpResponse<String> init = http.send(get(base, "/api/login_init").build(), HttpResponse.BodyHandlers.ofString());
        String nonce = String.valueOf(SimutJson.parseObject(init.body()).get("nonce"));
        String form = "user=" + URLEncoder.encode(user, StandardCharsets.UTF_8)
            + "&pass=" + SimutClient.sha256Latin1Hex(password) + "&nonce=" + nonce;
        HttpResponse<String> resp = http.send(HttpRequest.newBuilder(base.resolve("/api/login"))
            .timeout(REQ)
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

    private static HttpRequest.Builder get(URI base, String path) {
        return HttpRequest.newBuilder(base.resolve(path)).timeout(REQ).GET();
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
