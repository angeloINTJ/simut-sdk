package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.Map;

/**
 * Hardware bench check of the 503 that is not "busy": POST /api/calib answers 503 "NTP not synced" without
 * Retry-After while the board's clock is not trusted (WebManager_Calib.cpp), and the SDK must report it at once
 * instead of retrying it {@code maxBusyRetries} times, 5 s apart, and calling it busy.
 *
 * <p>Precondition: the board reports {@code ntp 0} in /api/status. On a board with internet, point its DNS at an
 * address that does not answer ({@code {"net":{"dns_auto":0,"dns1":"192.0.2.1","dns2":"192.0.2.2"}}}) and reboot:
 * the firmware also tries time.nist.gov and pool.ntp.org, so changing only {@code ntp_server} is not enough.
 * Environment: SIMUT_BENCH_URL (http or https), SIMUT_BENCH_SERVER_PASS (an account with PERM_CALIB) and, for https,
 * SIMUT_BENCH_CERT. Never prints secrets.
 */
public final class SimutBenchNtpTest {
    private static final Duration REQ = Duration.ofSeconds(20);
    private static final int RETRIES = 4;

    public static void main(String[] args) throws Exception {
        URI base = URI.create(requireEnv("SIMUT_BENCH_URL"));
        String serverPass = requireEnv("SIMUT_BENCH_SERVER_PASS");
        HttpClient.Builder hb = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(REQ);
        if ("https".equals(base.getScheme())) {
            hb.sslContext(SimutBenchHttpsTest.pinnedContext(Path.of(requireEnv("SIMUT_BENCH_CERT"))));
        }
        HttpClient http = hb.build();
        SimutConfig cfg = new SimutConfig(base, "server", serverPass, REQ, RETRIES, Duration.ofSeconds(2), Duration.ofSeconds(60));

        try (SimutClient srv = new SimutClient(cfg, http)) {
            assertTrue(!srv.getStatus().ntpSynced(), "Precondition: the board must report ntp 0 (see the class comment)");
            SimutSensor s = srv.listSensors().stream().filter(SimutSensor::active).findFirst().orElseThrow();

            long t0 = System.nanoTime();
            SimutException caught = null;
            try {
                srv.renameSensorsLive(Map.of(s.slot(), "NTPTEST"));
            } catch (SimutException ex) {
                caught = ex;
            }
            long ms = (System.nanoTime() - t0) / 1_000_000;
            assertTrue(caught != null, "The rename must not succeed while the clock is not trusted");
            assertTrue(!(caught instanceof SimutBusyException), "A 503 without Retry-After is not busy: " + caught);
            assertTrue(caught.getStatusCode() == 503 && caught.getMessage().contains("NTP not synced"),
                "Expected 503 NTP not synced, got " + caught.getStatusCode() + ": " + caught.getMessage());
            // One retry would sleep 5 s (Retry-After fallback); maxBusyRetries=4 of them would take 20 s.
            assertTrue(ms < 3000, "The SDK must not retry a 503 without Retry-After: took " + ms + " ms");
            System.out.println("NTP 1 OK: renameSensorsLive reports 503 NTP not synced in " + ms
                + " ms, as SimutApiException, with " + RETRIES + " busy retries configured");
        }
        checkFirmwareSends503WithoutRetryAfter(http, base, serverPass);
        System.out.println("ALL NTP BENCH CHECKS PASSED.");
    }

    /** The premise, read raw: the firmware's 503 here carries no Retry-After, unlike "Display in use". */
    private static void checkFirmwareSends503WithoutRetryAfter(HttpClient http, URI base, String serverPass) throws Exception {
        String token = rawLogin(http, base, "server", serverPass);
        HttpRequest post = HttpRequest.newBuilder(base.resolve("/api/calib"))
            .timeout(REQ)
            .header("Authorization", "Bearer " + token)
            .header("Content-Type", "application/json; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString("{\"sensors\":[{\"slot\":0,\"name\":\"NTPTEST\"}]}"))
            .build();
        HttpResponse<String> resp = http.send(post, HttpResponse.BodyHandlers.ofString());
        // The 5 s calibration rate limit is checked before the clock, and the SDK call above just used it: wait as
        // long as the board says, once.
        if (resp.statusCode() == 429) {
            int after = SimutClient.parseRetryAfter(resp.headers(), 5);
            Thread.sleep(after * 1000L + 250);
            resp = http.send(post, HttpResponse.BodyHandlers.ofString());
        }
        http.send(HttpRequest.newBuilder(base.resolve("/logout")).timeout(REQ).header("Authorization", "Bearer " + token)
            .GET().build(), HttpResponse.BodyHandlers.discarding());
        assertTrue(resp.statusCode() == 503 && resp.body().contains("NTP not synced"),
            "Premise: 503 NTP not synced, got " + resp.statusCode() + ": " + resp.body());
        assertTrue(resp.headers().firstValue("Retry-After").isEmpty(),
            "Premise: this 503 carries no Retry-After, got " + resp.headers().firstValue("Retry-After").orElse(""));
        System.out.println("NTP 2 OK: the firmware answers 503 NTP not synced without Retry-After");
    }

    private static String rawLogin(HttpClient http, URI base, String user, String password) throws Exception {
        HttpResponse<String> init = http.send(HttpRequest.newBuilder(base.resolve("/api/login_init")).timeout(REQ).GET().build(),
            HttpResponse.BodyHandlers.ofString());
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
