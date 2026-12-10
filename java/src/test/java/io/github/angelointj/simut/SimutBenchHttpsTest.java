package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutUser;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.time.Duration;
import java.util.HexFormat;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;

/**
 * Hardware bench checks of the SDK over HTTPS (pico_w_release with a certificate pair installed by POST /api/tls).
 * Over HTTPS the SDK sends the plaintext password on the encrypted channel and the firmware hashes it as Latin-1
 * (StorageManager::sha256Hex), so a password with a character from U+0080 to U+00FF must survive the forced change and
 * the voluntary change and log in afterwards. Environment: SIMUT_BENCH_HTTPS_URL (https://ip:port), SIMUT_BENCH_CERT
 * (the self-signed certificate PEM installed on the board; the only certificate this test trusts),
 * SIMUT_BENCH_ADMIN_PASS and SIMUT_BENCH_SERVER_PASS (the account {@link SimutBenchVerificationTest} creates). Never
 * prints secrets.
 *
 * <p>Destructive only to the account it creates itself; remove the pair afterwards with {@code system https off
 * confirm} on the serial console, and restore the flash backup after a bench session.
 */
public final class SimutBenchHttpsTest {
    private static final Duration REQ = Duration.ofSeconds(20);
    private static final String USER = "tlsu";
    private static final String PASS_1 = "senhã123";       // one character from U+0080..U+00FF
    private static final String PASS_2 = "çãoéü456x";      // four of them
    private static final String PASS_ABOVE_LATIN1 = "senh€1234"; // U+20AC has no Latin-1 byte

    public static void main(String[] args) throws Exception {
        URI base = URI.create(requireEnv("SIMUT_BENCH_HTTPS_URL"));
        Path certPem = Path.of(requireEnv("SIMUT_BENCH_CERT"));
        String adminPass = requireEnv("SIMUT_BENCH_ADMIN_PASS");
        String serverPass = requireEnv("SIMUT_BENCH_SERVER_PASS");
        assertTrue("https".equals(base.getScheme()), "SIMUT_BENCH_HTTPS_URL must be https://");

        checkDefaultTrustRefusesTheBoard(base);
        SSLContext ssl = pinnedContext(certPem);
        HttpClient pinned = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(REQ)
            .sslContext(ssl)
            .build();
        waitUntilNotLocked(pinned, base);
        checkServerKnowsItIsHttps(pinned, base, adminPass);

        SimutConfig admCfg = SimutConfig.https(base.getHost(), base.getPort(), "admin", adminPass);
        try (SimutClient admin = new SimutClient(admCfg, pinned)) {
            assertTrue(admin.login(), "Admin must log in over HTTPS without a pending change");
            String name = admin.getStatus().name();
            System.out.println("HTTPS 2 OK: the SDK logs in over TLS with the pinned certificate (board " + name + ")");

            CreatedUser created = admin.createUser(USER, SimutPermissions.PANEL_OPERATOR, null);
            try {
                checkFirmwareRefusesAboveLatin1(pinned, base, created.temporaryPassword());
                checkForcedChangeWithLatin1(pinned, admCfg, created.temporaryPassword());
                checkUtf8DigestIsRefused(pinned, base);
                checkVoluntaryChangeWithLatin1(pinned, admCfg);
            } finally {
                admin.deleteUser(idOf(admin, USER));
            }
            assertTrue(admin.listUsers().stream().noneMatch(u -> USER.equals(u.name())), "The test account must be gone");
        }
        boolean exercised = checkKeepAliveBoundaryOverTls(pinned, ssl, base, adminPass, withCredentials(admCfg, "server", serverPass));
        System.out.println(exercised ? "ALL HTTPS BENCH CHECKS PASSED."
            : "ALL HTTPS BENCH CHECKS PASSED; NOT EXERCISED (nothing proven about the resend there): [7]");
    }

    /** Negative control of the pin: without the board's certificate the handshake must fail, so TLS is really on. */
    private static void checkDefaultTrustRefusesTheBoard(URI base) throws Exception {
        HttpClient defaultTrust = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(REQ).build();
        try {
            defaultTrust.send(get(base, "/api/login_init").build(), HttpResponse.BodyHandlers.discarding());
        } catch (javax.net.ssl.SSLHandshakeException expected) {
            System.out.println("HTTPS 0 OK: the default trust store refuses the board's self-signed certificate");
            return;
        }
        throw new AssertionError("A client without the pinned certificate reached the board: TLS is not on");
    }

    /** Premise of the plaintext branch: the firmware takes p1/newpass as plaintext only when _serverIsHttps. */
    private static void checkServerKnowsItIsHttps(HttpClient pinned, URI base, String adminPass) throws Exception {
        HttpResponse<String> resp = loginResponse(pinned, base, "admin", SimutClient.sha256Latin1Hex(adminPass));
        assertTrue(resp.statusCode() == 200, "Raw admin login over HTTPS must answer 200, got " + resp.statusCode());
        String cookie = resp.headers().allValues("Set-Cookie").stream()
            .filter(c -> c.startsWith("SIMUTSESS=")).findFirst().orElse("");
        assertTrue(cookie.contains("Secure"), "Over HTTPS the session cookie carries Secure (_serverIsHttps)");
        pinned.send(withToken(get(base, "/logout"), tokenOf(resp)), HttpResponse.BodyHandlers.discarding());
        System.out.println("HTTPS 1 OK: the board serves TLS and marks the session cookie Secure");
    }

    /** Premise of validateNewPassword's U+00FF ceiling, then the SDK refusing before anything is sent. */
    private static void checkFirmwareRefusesAboveLatin1(HttpClient pinned, URI base, String tempPass) throws Exception {
        HttpResponse<String> login = loginResponse(pinned, base, USER, SimutClient.sha256Latin1Hex(tempPass));
        String token = tokenOf(login);
        String enc = URLEncoder.encode(PASS_ABOVE_LATIN1, StandardCharsets.UTF_8);
        HttpResponse<String> resp = pinned.send(withToken(HttpRequest.newBuilder(base.resolve("/api/force_chpass"))
            .timeout(REQ)
            .header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString("p1=" + enc + "&p2=" + enc)), token),
            HttpResponse.BodyHandlers.ofString());
        pinned.send(withToken(get(base, "/logout"), token), HttpResponse.BodyHandlers.discarding());
        assertTrue(resp.statusCode() == 400, "Premise: the firmware refuses a character above U+00FF over HTTPS, got "
            + resp.statusCode() + " " + resp.body());
        expectIae(() -> SimutClient.validateNewPassword(PASS_ABOVE_LATIN1), "SDK must refuse U+20AC before sending");
        System.out.println("HTTPS 3 OK: the firmware answers 400 to a password with U+20AC over HTTPS; the SDK refuses it first");
    }

    /** The forced change sends the plaintext over TLS; the login afterwards sends the Latin-1 digest. Both must agree. */
    private static void checkForcedChangeWithLatin1(HttpClient pinned, SimutConfig admCfg, String tempPass) {
        SimutConfig tmpCfg = withCredentials(admCfg, USER, tempPass);
        try (SimutClient user = new SimutClient(tmpCfg, pinned)) {
            assertTrue(!user.login(), "A new account must log in with the forced change pending");
            user.changeForcedPassword(PASS_1);
        }
        try (SimutClient again = new SimutClient(withCredentials(admCfg, USER, PASS_1), pinned)) {
            assertTrue(again.login(), "Login with the Latin-1 password set over HTTPS must succeed without a pending change");
        }
        System.out.println("HTTPS 4 OK: forced change to a password with U+00E3 over HTTPS, then login with it");
    }

    /** Negative control: the digest of the UTF-8 bytes (what a client hashing UTF-8 would send) must be refused. */
    private static void checkUtf8DigestIsRefused(HttpClient pinned, URI base) throws Exception {
        String utf8Digest = HexFormat.of().formatHex(
            MessageDigest.getInstance("SHA-256").digest(PASS_1.getBytes(StandardCharsets.UTF_8)));
        assertTrue(!utf8Digest.equals(SimutClient.sha256Latin1Hex(PASS_1)), "Control: the two digests must differ");
        HttpResponse<String> resp = loginResponse(pinned, base, USER, utf8Digest);
        assertTrue(resp.statusCode() == 401, "The UTF-8 digest of the password must be refused, got " + resp.statusCode());
        System.out.println("HTTPS 5 OK: the UTF-8 digest of the same password is refused (401), so the encoding is what matched");
    }

    /** login_chpass over HTTPS with Latin-1 on both sides, then login with the new one. */
    private static void checkVoluntaryChangeWithLatin1(HttpClient pinned, SimutConfig admCfg) throws Exception {
        try (SimutClient user = new SimutClient(withCredentials(admCfg, USER, PASS_1), pinned)) {
            callAfterLockout(() -> user.changePassword(USER, PASS_1, PASS_2));
        }
        try (SimutClient again = new SimutClient(withCredentials(admCfg, USER, PASS_2), pinned)) {
            assertTrue(again.login(), "Login with the second Latin-1 password must succeed");
        }
        System.out.println("HTTPS 6 OK: voluntary change between two Latin-1 passwords over HTTPS, then login with the new one");
    }

    /**
     * The idle drop over TLS, at the instant the board closes (BenchKeepAlive): the plain control fails when the race
     * happens, and the SDK's public path must never fail.
     */
    private static boolean checkKeepAliveBoundaryOverTls(HttpClient pinned, SSLContext ssl, URI base, String adminPass,
        SimutConfig srvCfg) throws Exception {
        HttpResponse<String> login = loginResponse(pinned, base, "admin", SimutClient.sha256Latin1Hex(adminPass));
        String token = tokenOf(login);
        String dry = "{\"alarms\":{\"sensors\":[]}}";
        HttpRequest control = withToken(HttpRequest.newBuilder(base.resolve("/api/commit_all"))
            .timeout(REQ)
            .header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString("_dry=1&_payload=" + URLEncoder.encode(dry, StandardCharsets.UTF_8))),
            token);
        long close = BenchKeepAlive.measureIdleCloseMs(base, ssl);
        BenchKeepAlive.CountingClient counted = new BenchKeepAlive.CountingClient(pinned);
        BenchKeepAlive.Result r;
        try (SimutClient sdk = new SimutClient(srvCfg, counted)) {
            r = BenchKeepAlive.sweep(pinned, control, counted, () -> sdk.commitAll(dry, true, false, false), close);
        }
        pinned.send(withToken(get(base, "/logout"), token), HttpResponse.BodyHandlers.discarding());
        assertTrue(r.sdkFailed() == 0, "The SDK path must never fail at the keep-alive boundary: " + r.describe());
        System.out.println("HTTPS 7 " + (r.exercised() ? "OK" : "NOT EXERCISED") + ": " + r.describe());
        return r.exercised();
    }

    /**
     * Waits out the login lockout the negative control left (2 s after one failure), by watching the device say it is
     * over. Only the lockout refusal is retried: 403 with err 2 (login_init's locked:true, or respondIfLockedOut), which
     * does not add to the penalty. A wrong password is 401 with err 2 as well, and retrying it would double the
     * lockout at every turn, so it fails at once.
     */
    private static void callAfterLockout(Runnable call) throws InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(30).toNanos();
        while (true) {
            try {
                call.run();
                return;
            } catch (SimutAuthException ex) {
                if (ex.getStatusCode() != 403 || ex.getErrCode() != 2 || System.nanoTime() > deadline) {
                    throw ex;
                }
                Thread.sleep(250);
            }
        }
    }

    /**
     * The lockout is per client IP and outlives a run: a run that failed on a login leaves this one locked for up to
     * 2^n s. Read it from login_init until the device says it is over, so an earlier run is not reported as this one.
     */
    private static void waitUntilNotLocked(HttpClient http, URI base) throws IOException, InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(90).toNanos();
        while (true) {
            HttpResponse<String> init = http.send(get(base, "/api/login_init").build(), HttpResponse.BodyHandlers.ofString());
            if (!Boolean.TRUE.equals(SimutJson.parseObject(init.body()).get("locked"))) {
                return;
            }
            assertTrue(System.nanoTime() < deadline, "The board kept this IP locked out for 90 s: " + init.body());
            Thread.sleep(500);
        }
    }

    private static SimutConfig withCredentials(SimutConfig c, String user, String pass) {
        return new SimutConfig(c.baseUri(), user, pass, REQ, c.maxBusyRetries(), c.rebootPollInterval(), c.rebootTimeout());
    }

    /** An SSLContext that trusts only the certificates in {@code pem}: the board's self-signed pair, nothing else. */
    static SSLContext pinnedContext(Path pem) throws Exception {
        KeyStore trust = KeyStore.getInstance(KeyStore.getDefaultType());
        trust.load(null, null);
        int n = 0;
        try (InputStream in = Files.newInputStream(pem)) {
            for (Certificate c : CertificateFactory.getInstance("X.509").generateCertificates(in)) {
                trust.setCertificateEntry("bench-" + n++, c);
            }
        }
        assertTrue(n > 0, "No certificate in " + pem);
        TrustManagerFactory tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        tmf.init(trust);
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, tmf.getTrustManagers(), null);
        return ctx;
    }

    private static HttpResponse<String> loginResponse(HttpClient http, URI base, String user, String passDigest)
        throws IOException, InterruptedException {
        HttpResponse<String> init = http.send(get(base, "/api/login_init").build(), HttpResponse.BodyHandlers.ofString());
        String nonce = String.valueOf(SimutJson.parseObject(init.body()).get("nonce"));
        String form = "user=" + URLEncoder.encode(user, StandardCharsets.UTF_8) + "&pass=" + passDigest + "&nonce=" + nonce;
        return http.send(HttpRequest.newBuilder(base.resolve("/api/login"))
            .timeout(REQ)
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private static String tokenOf(HttpResponse<String> login) {
        for (String cookie : login.headers().allValues("Set-Cookie")) {
            for (String part : cookie.split(";")) {
                if (part.trim().startsWith("SIMUTSESS=")) {
                    return part.trim().substring("SIMUTSESS=".length());
                }
            }
        }
        throw new AssertionError("Login answered " + login.statusCode() + " without a session cookie");
    }

    private static HttpRequest.Builder get(URI base, String path) {
        return HttpRequest.newBuilder(base.resolve(path)).timeout(REQ).GET();
    }

    private static HttpRequest withToken(HttpRequest.Builder b, String token) {
        return b.header("Authorization", "Bearer " + token).build();
    }

    private static int idOf(SimutClient c, String name) {
        return c.listUsers().stream().filter(u -> u.name().equals(name)).findFirst().map(SimutUser::id).orElseThrow();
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
