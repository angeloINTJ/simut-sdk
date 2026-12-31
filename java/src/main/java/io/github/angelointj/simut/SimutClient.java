package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.SimutException.SimutPasswordChangeRequiredException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.CalibrationSnapshot;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CommitResult.IssuedCredential;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.DeviceStatus.LiveReading;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.ScanFoundSensor;
import io.github.angelointj.simut.model.SensorDetail;
import io.github.angelointj.simut.model.SensorDetail.CalibrationPoint;
import io.github.angelointj.simut.model.SensorDetail.ChannelDetail;
import io.github.angelointj.simut.model.SensorDetail.PinAssignment;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;
import io.github.angelointj.simut.model.TerminalSnapshot;
import io.github.angelointj.simut.model.TerminalSnapshot.Channel;
import io.github.angelointj.simut.model.TerminalSnapshot.Operation;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpHeaders;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Thread-safe client for a single SIMUT device.
 * Serializes all HTTP requests with a {@link ReentrantLock} (one request at a time per device),
 * manages {@code SIMUTSESS} Bearer tokens, handles {@code 503 Display in use} retries,
 * and translates firmware quirks into typed Java models and exceptions.
 *
 * <p><b>Note on blocking:</b> {@code 503 Display in use} / {@code 429} retries sleep for
 * {@code Retry-After} seconds <i>while holding the device lock</i>. This is intentional (the
 * firmware serves one request at a time and a concurrent request would also receive 503), but it
 * means other threads calling the same device block for up to
 * {@code maxBusyRetries * Retry-After} seconds. {@link #close()} does not wait that out: it wakes the sleeping call,
 * which ends with {@link SimutException} ("SimutClient is closed"), and so ends every call asleep in
 * {@link #waitForOnline(Duration)} or {@link #scanSensors(Duration)}.
 */
public final class SimutClient implements AutoCloseable {
    /** Longest maintenance window the firmware accepts: 30 days ({@code MAINT_MAX_SEC}, SystemDefs_Records.h). */
    public static final int MAINT_MAX_SEC = 30 * 24 * 3600;

    /**
     * Upper bound for a {@code Retry-After} the client sleeps on. Firmware values are 1, 3, 5 or (from v3.2.4-pro,
     * during post-OTA trial hold on Pico 2 W) 60 s; a larger one (a proxy, a hostile device) would park the calling
     * thread, with the device lock held, for as long as it says.
     */
    static final int MAX_RETRY_AFTER_SEC = 60;

    /**
     * Largest answer the client reads from a device: 256 KiB. Real answers are a few KiB (the biggest, {@code /api/config}
     * and {@code /api/sensors} with 16 slots, stay well under 64 KiB); without a cap a hostile or broken device answering
     * with an endless chunked body, or a Content-Length of 4 GB, ran a 256 MiB JVM out of memory in the HttpClient selector
     * thread that every device of a registry shares (reproduced 2026-12-10).
     */
    static final int MAX_RESPONSE_BYTES = 256 * 1024;

    /** Characters of a device answer that an exception message keeps; the whole text stays in the exception's body. */
    static final int MESSAGE_BODY_CHARS = 200;

    /**
     * Longest wait for a logout (shorter when {@code requestTimeout} is). A logout that never arrives costs only a session
     * the device drops by itself after 15 idle minutes; waiting the full request timeout for each device that went off the
     * network made an undeploy with 50 such devices take 500 s (measured 2026-12-10).
     */
    static final Duration LOGOUT_TIMEOUT = Duration.ofSeconds(3);

    private final SimutConfig config;
    private final HttpClient http;
    /** Whether {@link #http} was created by this client, which then closes it; a caller-supplied one is the caller's. */
    private final boolean ownsHttp;
    private final ReentrantLock lock = new ReentrantLock();
    /**
     * One sensor scan at a time. The firmware hands a finished scan to the first reader and forgets it
     * (SensorManager::getScanResults, COMPLETE then IDLE) and answers "scanning" for a scanner that is IDLE, so two
     * interleaved scans leave one of them polling until its timeout. It is not the device lock: between two polls
     * the other calls of the client go on.
     */
    private final ReentrantLock scanLock = new ReentrantLock();
    /** Counted down by {@link #close()}: wakes the calls asleep between two attempts or two polls. */
    private final CountDownLatch closeSignal = new CountDownLatch(1);
    private volatile String token;
    private volatile String currentPassword;
    /**
     * Set by {@link #close()}. A closed client never logs in again, so a task still queued for it (for example a
     * registry sync that starts after {@code remove()}/{@code close()}) cannot open a session nobody logs out,
     * which would also invalidate the token of a newer client of the same account (one session per account).
     */
    private volatile boolean closed;
    /**
     * The serial the device must announce in {@code /api/login_init} before this client sends it the password hash, or
     * {@code null} to accept any (set by {@link SimutClientRegistry#register}). It catches an address that now belongs to
     * another board (a DHCP lease that moved, a board swapped), whose data would otherwise be stored under the wrong uid
     * and whose accounts the server would change. It does not stop someone who answers with the expected serial on
     * purpose: against that, HTTPS with the device's certificate pinned.
     */
    private volatile String expectedSerial;

    /**
     * Creates a client backed by an {@link HttpClient} that it creates itself (HTTP/1.1, never following redirects)
     * and, on Java 21 and newer, closes in {@link #close()}.
     *
     * @param config how to reach the device and with which service account; must not be {@code null}
     */
    public SimutClient(SimutConfig config) {
        this(config, HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(config.requestTimeout())
            .build(), true);
    }

    /**
     * Creates a client backed by a caller-supplied {@link HttpClient}.
     * Useful for sharing a single {@code HttpClient} across many devices or providing
     * a custom {@code SSLContext} for internal/self-signed device certificates.
     *
     * @param config how to reach the device and with which service account; must not be {@code null}
     * @param http the client that sends the requests; {@link #close()} leaves it open; must not be {@code null}
     * @throws IllegalArgumentException if {@code http} follows redirects, since a redirect would carry the password
     *     hash to another host
     */
    public SimutClient(SimutConfig config, HttpClient http) {
        this(config, refuseRedirects(http), false);
    }

    /**
     * Refuses an {@link HttpClient} that follows redirects: the client posts the password hash (and, over HTTPS, the
     * passwords of a change) to {@code /api/login}, and a redirect answered by whoever sits at the device's address would
     * make the JDK post them again to another host. The SDK's own clients never follow redirects.
     */
    static HttpClient refuseRedirects(HttpClient http) {
        Objects.requireNonNull(http, "http is required");
        if (http.followRedirects() != HttpClient.Redirect.NEVER) {
            throw new IllegalArgumentException("The HttpClient must not follow redirects (followRedirects is "
                + http.followRedirects() + "): a redirect would carry the password hash to another host");
        }
        return http;
    }

    /** See {@link #expectedSerial}; package-private for the registry, which knows the uid. */
    void expectSerial(String serial) {
        this.expectedSerial = serial;
    }

    private SimutClient(SimutConfig config, HttpClient http, boolean ownsHttp) {
        this.config = Objects.requireNonNull(config, "config is required");
        this.http = Objects.requireNonNull(http, "http is required");
        this.ownsHttp = ownsHttp;
        this.currentPassword = config.password();
    }

    /**
     * Closes an {@link HttpClient} this SDK created. Java 21 made {@code HttpClient} {@link AutoCloseable}: its
     * {@code close()} lets the requests in flight finish and then stops the client's selector thread, which otherwise
     * runs until the client is garbage collected: in Tomcat it outlived the undeploy of the web application that
     * started it. Before Java 21 there is nothing to call, and the thread ends with the client.
     */
    static void abortOwnedHttpClient(HttpClient http) {
        try {
            // HttpClient.shutdownNow() exists from Java 21; looked up on the public class, which the facade overrides.
            HttpClient.class.getMethod("shutdownNow").invoke(http);
        } catch (ReflectiveOperationException | RuntimeException e) {
            // Java 17 has no shutdownNow(): nothing is aborted, and close() below does nothing either.
        }
        closeOwnedHttpClient(http);
    }

    static void closeOwnedHttpClient(HttpClient http) {
        if (http instanceof AutoCloseable closeable) {
            try {
                closeable.close();
            } catch (Exception e) {
                // Best effort, like the logout before it: closing never throws at the caller.
            }
        }
    }

    HttpClient httpClient() {
        return http;
    }

    /**
     * Returns the configuration this client was created with.
     *
     * @return the configuration given to the constructor
     */
    public SimutConfig getConfig() {
        return config;
    }

    /**
     * Authenticates with the device using the 2-step nonce + SHA-256 (Latin-1) flow.
     *
     * @return {@code true} if login succeeded and redirect is {@code "/"},
     *         {@code false} if a forced password change is pending ({@code "/force_chpass"}).
     * @throws SimutAuthException if the device refuses the login, for example with a wrong password or a lockout
     * @throws SimutException if the device cannot be reached or the client is closed
     */
    public boolean login() {
        lock.lock();
        try {
            return loginLocked();
        } finally {
            lock.unlock();
        }
    }

    /** Ends the current session via {@code GET /logout}. */
    public void logout() {
        lock.lock();
        try {
            if (token == null) return;
            Duration timeout = config.requestTimeout().compareTo(LOGOUT_TIMEOUT) < 0 ? config.requestTimeout() : LOGOUT_TIMEOUT;
            HttpRequest req = HttpRequest.newBuilder(uri("/logout"))
                .timeout(timeout)
                .header("Authorization", "Bearer " + token)
                .GET()
                .build();
            try {
                boundedSend(http, req);
            } catch (IOException | InterruptedException e) {
                if (e instanceof InterruptedException) Thread.currentThread().interrupt();
            } finally {
                token = null;
            }
        } finally {
            lock.unlock();
        }
    }

    /**
     * Logs out and marks the client closed: every later call that needs a session throws {@link SimutException}.
     * A call asleep in a busy retry or a polling loop is woken first and fails with "SimutClient is closed": that
     * sleep holds the device lock, which the logout needs, and used to keep {@code close()} (and
     * {@code SimutClientRegistry.remove()}) waiting for {@code maxBusyRetries} times {@code Retry-After}.
     *
     * <p>On Java 21 and newer it also closes the {@link HttpClient} that {@link #SimutClient(SimutConfig)} created. An
     * {@code HttpClient} passed to {@link #SimutClient(SimutConfig, HttpClient)} stays open: it belongs to the caller.
     */
    @Override
    public void close() {
        closed = true;
        closeSignal.countDown();
        try {
            logout();
        } finally {
            if (ownsHttp) {
                closeOwnedHttpClient(http);
            }
        }
    }

    /**
     * Completes a pending mandatory password change ({@code POST /api/force_chpass}).
     *
     * <p>The firmware answers {@code 403 Forbidden} to this route both to a request with no valid session and to an account
     * with no change pending (handleApiForceChpass, WebManager_Auth.cpp), and nothing in the answer tells which. A session
     * ends after 15 minutes idle, or when the same account logs in elsewhere (allocSessionSlot gives the account's slot to the
     * newest login, WebManager_Auth.cpp), and this client logs in again only on a 401: every later call got the same
     * 403 and the dead token was never dropped. Now a 403 on a token this client already held drops the token, logs in once
     * more (the account still has the change pending, so that login also returns {@code false}, with a new session) and
     * sends the change again. A second 403 means nothing is pending and is thrown as {@link SimutApiException} with status
     * 403, as before; the price of that case is one more login, because then the two answers cannot be told apart. A 403 on
     * a session this very call opened is thrown at once: that session is live, so nothing is pending.
     *
     * @param newPassword the new password: at least 8 characters, with an ASCII letter and an ASCII digit, no control
     *     character, none above U+00FF, and neither 64 characters nor 64 bytes in UTF-8 (the length of a SHA-256 in hex,
     *     which the device reads as the digest); must not be {@code null}
     * @throws IllegalArgumentException if {@code newPassword} breaks those rules; nothing is sent
     * @throws SimutApiException with status 403 if the account has no password change pending
     * @throws SimutException if the request fails, the device answers with another error or the client is closed
     */
    public void changeForcedPassword(String newPassword) {
        Objects.requireNonNull(newPassword, "newPassword is required");
        validateNewPassword(newPassword);
        String encoded = config.isHttps() ? newPassword : sha256Latin1Hex(newPassword);
        Map<String, String> form = new LinkedHashMap<>();
        form.put("p1", encoded);
        form.put("p2", encoded);
        // Held across the request AND the update of currentPassword: a relogin by another thread in between would
        // still send the old password, which the device then refuses with 401 and an exponential lockout penalty.
        lock.lock();
        try {
            // Only a token held from before can have died: a session that executeAuthenticated opens for this call is live.
            boolean heldToken = token != null;
            HttpResponse<String> resp = executeAuthenticated("POST", "/api/force_chpass", form, false);
            if (resp.statusCode() == 403 && heldToken) {
                // Perhaps a lost session (see above). With the token dropped, executeAuthenticated logs in again; the lock is
                // held, so no other request of this client runs between that login and the resend.
                token = null;
                resp = executeAuthenticated("POST", "/api/force_chpass", form, false);
            }
            if (resp.statusCode() == 403) {
                throw new SimutApiException(403, "Forbidden: no pending password change or unauthenticated", resp.body());
            }
            if (resp.statusCode() != 200) {
                throw toApiException(resp);
            }
            this.currentPassword = newPassword;
        } finally {
            lock.unlock();
        }
    }

    /**
     * Pre-auth voluntary password change ({@code POST /api/login_chpass}).
     *
     * <p>When {@code username} is this client's own account (compared exactly, case included), the client then
     * uses the new password and logs in again on its next call.
     *
     * @param username the account whose password changes; must not be {@code null}
     * @param oldPassword the current password of that account; must not be {@code null}. Over HTTPS it travels as typed,
     *     and firmware v3.1.0-pro and newer reads one of exactly 64 bytes in UTF-8 as the password's SHA-256, as its login page
     *     does. To change such a password over HTTPS on that firmware, pass {@link #sha256Latin1Hex(String)} of it here;
     *     over HTTP nothing changes, because the client always sends the digest there
     * @param newPassword the new password, under the rules of {@link #changeForcedPassword(String)}; not {@code null}
     * @throws IllegalArgumentException if {@code newPassword} breaks those rules; nothing is sent
     * @throws SimutAuthException if the device refuses the change, for example with a wrong old password or a lockout
     * @throws SimutException if the device cannot be reached or sends an answer the client cannot read
     */
    public void changePassword(String username, String oldPassword, String newPassword) {
        Objects.requireNonNull(username, "username is required");
        Objects.requireNonNull(oldPassword, "oldPassword is required");
        Objects.requireNonNull(newPassword, "newPassword is required");
        validateNewPassword(newPassword);
        lock.lock();
        try {
            String nonce = fetchNonceLocked();
            Map<String, String> form = new LinkedHashMap<>();
            form.put("user", username);
            form.put("oldpass", config.isHttps() ? oldPassword : sha256Latin1Hex(oldPassword));
            form.put("newpass", config.isHttps() ? newPassword : sha256Latin1Hex(newPassword));
            form.put("nonce", nonce);
            HttpResponse<String> resp = sendForm("/api/login_chpass", form, null);
            if (resp.statusCode() != 200) {
                throw parseAuthError(resp);
            }
            // Exact comparison on purpose: the firmware finds the account with `!=` on the stored name for login and for
            // this call alike (PasswordCheck.h), so a name that differs only in case is not this client's account.
            if (username.equals(config.username())) {
                this.currentPassword = newPassword;
                this.token = null;
            }
        } finally {
            lock.unlock();
        }
    }

    /**
     * Lists the user accounts of the device ({@code GET /api/users}).
     *
     * @return the accounts, as an unmodifiable list
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public List<SimutUser> listUsers() {
        HttpResponse<String> resp = executeAuthenticated("GET", "/api/users", null, false);
        if (resp.statusCode() != 200) throw toApiException(resp);
        List<Object> arr = SimutJson.parseArray(resp.body());
        List<SimutUser> users = new ArrayList<>(arr.size());
        for (Object item : arr) {
            Map<String, Object> m = asMap(item);
            Boolean hasPin = m.containsKey("pin") ? asBool(m.get("pin")) : null;
            users.add(new SimutUser(requireInt(m, "id"), requireText(m, "name"), requireInt(m, "perms"), hasPin));
        }
        return Collections.unmodifiableList(users);
    }

    /**
     * Reads the panel PIN policy the device enforces ({@code GET /api/config}).
     *
     * @return the policy; a field the device omits takes the default documented in {@link PinPolicy}
     * @throws SimutApiException with status 403 if the account lacks {@link SimutPermissions#SYS_CONFIG}
     * @throws SimutException if the request fails, the device answers with another error or the client is closed
     */
    public PinPolicy getPinPolicy() {
        HttpResponse<String> resp = executeAuthenticated("GET", "/api/config", null, false);
        if (resp.statusCode() != 200) throw toApiException(resp);
        Map<String, Object> m = SimutJson.parseObject(resp.body());
        int min = m.containsKey("pin_min") ? asInt(m.get("pin_min")) : 4;
        int max = m.containsKey("pin_max") ? asInt(m.get("pin_max")) : 8;
        int kb = m.containsKey("pin_kb") ? asInt(m.get("pin_kb")) : 3;
        int alpha = m.containsKey("pin_alpha") ? asInt(m.get("pin_alpha")) : 0;
        return new PinPolicy(min, max, kb, alpha);
    }

    /**
     * Creates a new user account and returns its one-time temporary password.
     * If {@code pin} is provided and the device rejects {@code users.pin}, the account
     * is still created without a PIN and {@link CreatedUser#pinRejected()} is {@code true}.
     *
     * @param name the account name: 1 to 15 UTF-8 bytes once trimmed, with no control character, lone surrogate,
     *     double quote, backslash, closing bracket or closing brace, and not one of the {@code commit_all} section names
     *     ({@code sys}, {@code slots}, {@code calib}, {@code alarms}, {@code net}, {@code users}); must not be
     *     {@code null}. The device refuses {@code admin} and, from firmware v3.1.0-pro on, {@code server}, in any case,
     *     with {@code users.name}
     * @param perms the permission bits of the account, as in {@link SimutPermissions}
     * @param pin the panel PIN, or {@code null} or empty for an account without one; it is checked against the
     *     device's PIN policy or, if the account cannot read that policy, must be made of {@code [0-9A-Za-z]}
     * @return the account name and its one-time temporary password, and whether the device refused the PIN
     * @throws IllegalArgumentException if {@code name} is not acceptable, or the account cannot read the PIN policy
     *     and {@code pin} is blank or has a character outside {@code [0-9A-Za-z]}
     * @throws SimutRejectedException if the device creates no account, for example for {@code perms} outside the
     *     caller's mask or a reserved name
     * @throws SimutException if {@code pin} does not match the PIN policy, the request fails, the device answers with
     *     an error or the client is closed
     */
    public CreatedUser createUser(String name, int perms, String pin) {
        Objects.requireNonNull(name, "name is required");
        validateUserName(name);
        Map<String, Object> action = new LinkedHashMap<>();
        action.put("type", "add");
        action.put("name", name);
        action.put("perms", perms);
        if (pin != null && !pin.isEmpty()) {
            action.put("pin", preparePinForWrite(pin));
        }
        CommitResult res = commitAll(SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action)))), false, false, false);
        if (res.creds().isEmpty()) {
            throw new SimutRejectedException("User creation rejected: " + excerpt(String.valueOf(res.rejected())), res.rejected(), res);
        }
        IssuedCredential cred = res.creds().get(0);
        boolean pinRejected = res.rejected().contains("users.pin");
        return new CreatedUser(cred.username(), cred.password(), pinRejected);
    }

    /**
     * Sets a user's panel PIN and waits for the device to come back if it reboots; the same as
     * {@link #setUserPin(int, String, boolean)} with {@code waitForReboot} set to {@code true}.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @param pin the new PIN, checked against the device's PIN policy; must not be {@code null}
     * @return the result of the commit
     * @throws IllegalArgumentException if the account cannot read the PIN policy and {@code pin} is blank or has a
     *     character outside {@code [0-9A-Za-z]}
     * @throws SimutRejectedException if the device refuses the PIN
     * @throws SimutException if {@code pin} does not match the PIN policy, the request fails, the client is closed or
     *     the device is not back online within {@link SimutConfig#rebootTimeout()}
     */
    public CommitResult setUserPin(int userId, String pin) {
        return setUserPin(userId, pin, true);
    }

    /**
     * Sets a user's panel PIN. Setting the admin's ({@code id=0}) first non-factory PIN
     * triggers a device reboot ({@code reboot_for: ["web"]}); when {@code waitForReboot}
     * is {@code true}, this method waits until the device is back online. From firmware v3.1.0-pro on, the
     * {@code server} account never has a PIN: the device answers {@code users.id}, here and in {@link #clearUserPin(int)}.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @param pin the new PIN, checked against the device's PIN policy; must not be {@code null}
     * @param waitForReboot whether to wait for the device to come back online when the commit reboots it
     * @return the result of the commit
     * @throws IllegalArgumentException if the account cannot read the PIN policy and {@code pin} is blank or has a
     *     character outside {@code [0-9A-Za-z]}
     * @throws SimutRejectedException if the device refuses the PIN
     * @throws SimutException if {@code pin} does not match the PIN policy, the request fails, the client is closed or
     *     the device is not back online within {@link SimutConfig#rebootTimeout()}
     */
    public CommitResult setUserPin(int userId, String pin, boolean waitForReboot) {
        Objects.requireNonNull(pin, "pin is required (use clearUserPin to remove)");
        String prepared = preparePinForWrite(pin);
        Map<String, Object> action = new LinkedHashMap<>();
        action.put("type", "pin");
        action.put("id", userId);
        action.put("pin", prepared);
        CommitResult res = commitAll(SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action)))), false, false, false);
        if (!res.rejected().isEmpty()) {
            throw new SimutRejectedException("PIN update rejected: " + excerpt(String.valueOf(res.rejected())), res.rejected(), res);
        }
        if (res.reboot() && waitForReboot) {
            waitForOnline(config.rebootTimeout());
        }
        return res;
    }

    /**
     * Removes the panel PIN of a user.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @throws SimutRejectedException if the device refuses the removal
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public void clearUserPin(int userId) {
        Map<String, Object> action = new LinkedHashMap<>();
        action.put("type", "pin");
        action.put("id", userId);
        action.put("pin", "");
        CommitResult res = commitAll(SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action)))), false, false, false);
        if (!res.rejected().isEmpty()) {
            throw new SimutRejectedException("PIN clear rejected: " + excerpt(String.valueOf(res.rejected())), res.rejected(), res);
        }
    }

    /**
     * Resets the password of a user: the device issues a new one-time temporary password.
     *
     * <p>From firmware v3.1.0-pro on, the password of the {@code server} account is reset only by an admin (id 0, or an
     * account holding {@link SimutPermissions#FULL_ADMIN}) or by the {@code server} account itself; anyone else gets
     * {@code users.id}. The one-time password is how a platform gets that account: it logs in with it, gets a pending
     * forced change and completes it with {@link #changeForcedPassword(String)}. An account that resets its own password
     * loses its session at the next request, because its password changed; when the reset targets this client's own
     * account, the client adopts the returned temporary password and clears its session token so the next request logs
     * in with it and receives {@link SimutPasswordChangeRequiredException} instead of failing with the old password.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @return the account name and its temporary password, which the device returns only once
     * @throws SimutRejectedException if the device refuses the reset or issues no credential
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public IssuedCredential resetUserPassword(int userId) {
        Map<String, Object> action = Map.of("type", "reset", "id", userId);
        String payload = SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action))));
        lock.lock();
        try {
            CommitResult res = commitAll(payload, false, false, false);
            if (res.creds().isEmpty() || !res.rejected().isEmpty()) {
                throw new SimutRejectedException("Password reset rejected: " + excerpt(String.valueOf(res.rejected())), res.rejected(), res);
            }
            IssuedCredential cred = res.creds().get(0);
            adoptIssuedCredentialLocked(cred);
            return cred;
        } finally {
            lock.unlock();
        }
    }

    /**
     * Deletes a user account. From firmware v3.1.0-pro on, nobody deletes the {@code server} account: the device answers
     * {@code users.id}.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @throws SimutRejectedException if the device refuses the deletion
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public void deleteUser(int userId) {
        Map<String, Object> action = Map.of("type", "del", "id", userId);
        CommitResult res = commitAll(SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action)))), false, false, false);
        if (!res.rejected().isEmpty()) {
            throw new SimutRejectedException("User deletion rejected: " + res.rejected(), res.rejected(), res);
        }
    }

    /**
     * Changes the permission bits of an account and nothing else ({@code {"type":"perm"}} in {@code users.actions}, firmware
     * v3.1.0-pro and newer). The password, a pending forced change and the panel PIN stay, the device does not reboot, and
     * an open web session of that account takes the new bits at its next request.
     *
     * <p>The device decides who may change whom, and refuses the account with {@code users.id} and the bits with
     * {@code users.perms}:
     * <ul>
     *   <li>an admin (id 0, or an account holding {@link SimutPermissions#FULL_ADMIN}) changes any account but id 0 and
     *       its own, and writes any of the {@link SimutPermissions#ALL_BITS};</li>
     *   <li>the {@code server} account changes any account but its own and an admin's;</li>
     *   <li>any other account with {@link SimutPermissions#USER_MGR} changes only accounts whose bits are all within its
     *       own, never an admin, the {@code server} account or itself.</li>
     * </ul>
     * Everyone but an admin may take any bit away and add only bits it holds itself.
     *
     * <p>Firmware v3.0.4-pro has no such action and answers {@code users.type}; there,
     * {@link #updateUserPermissions(int, String, int, String)} re-creates the account instead.
     *
     * @param userId the id of the account, as in {@link SimutUser#id()}
     * @param perms the new permission bits, up to {@link SimutPermissions#ALL_BITS} on v3.3.0-pro or later,
     *     {@link SimutPermissions#LEGACY_ALL_BITS} on older firmware
     * @return the result of the commit
     * @throws SimutRejectedException if the device refuses the change; on firmware older than v3.1.0-pro the rejection is
     *     {@code users.type}, and the message says so
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public CommitResult setUserPermissions(int userId, int perms) {
        Map<String, Object> action = new LinkedHashMap<>();
        action.put("type", "perm");
        action.put("id", userId);
        action.put("perms", perms);
        CommitResult res = commitAll(SimutJson.stringify(Map.of("users", Map.of("actions", List.of(action)))), false, false, false);
        if (!res.rejected().isEmpty()) {
            // users.type is the only answer a device without the action gives: say what it means instead of leaving the
            // caller to guess between a typo in the SDK and an old firmware.
            String hint = res.rejected().contains("users.type")
                ? " (the firmware has no perm action: it is older than v3.1.0-pro; there, updateUserPermissions re-creates the account)"
                : "";
            throw new SimutRejectedException("Permission change rejected: " + excerpt(String.valueOf(res.rejected())) + hint,
                res.rejected(), res);
        }
        return res;
    }

    /**
     * Changes an existing user's permissions by deleting and re-creating the account, the only way on firmware older than
     * v3.1.0-pro; from v3.1.0-pro on, {@link #setUserPermissions(int, int)} changes the bits and keeps the password and the
     * PIN. The new account receives a fresh temporary password.
     *
     * <p>From v3.1.0-pro on the {@code server} account cannot be deleted, so for it the dry run below is refused with
     * {@code users.id} and the account is left as it was. When the re-created account is this client's own account, the
     * client adopts the returned temporary password and clears its session token so the next request logs in with it and
     * receives {@link SimutPasswordChangeRequiredException} instead of failing with the old password.
     *
     * <p>The firmware applies {@code users.actions} one by one, so a single live {@code del}+{@code add}
     * commit is NOT atomic: if {@code add} is rejected (e.g. {@code users.perms} outside the caller's mask,
     * {@code users.full}), the {@code del} has already happened and the account is lost. To avoid that,
     * the payload is first validated with {@code _dry=1}; the live commit is only sent if the dry run has
     * no rejection other than {@code users.pin} (a rejected PIN still creates the account, see
     * {@link CreatedUser#pinRejected()}).
     *
     * @param userId the id of the account to re-create, as in {@link SimutUser#id()}
     * @param name the name of the new account, which must not be {@code null}; the rules of
     *     {@link #createUser(String, int, String)} apply
     * @param newPerms the permission bits of the new account, as in {@link SimutPermissions}
     * @param pin the panel PIN of the new account, or {@code null} or empty for none, as in {@code createUser}
     * @return the account name and its new one-time temporary password, and whether the device refused the PIN
     * @throws IllegalArgumentException if {@code name} is not acceptable, or the account cannot read the PIN policy
     *     and {@code pin} is blank or has a character outside {@code [0-9A-Za-z]}
     * @throws SimutRejectedException if the device rejects the dry run, which leaves the account untouched, or the
     *     commit itself
     * @throws SimutException if {@code pin} does not match the PIN policy, the request fails, the device answers with
     *     an error or the client is closed
     */
    public CreatedUser updateUserPermissions(int userId, String name, int newPerms, String pin) {
        Objects.requireNonNull(name, "name is required");
        validateUserName(name);
        List<Map<String, Object>> actions = new ArrayList<>();
        actions.add(Map.of("type", "del", "id", userId));
        Map<String, Object> add = new LinkedHashMap<>();
        add.put("type", "add");
        add.put("name", name);
        add.put("perms", newPerms);
        if (pin != null && !pin.isEmpty()) {
            add.put("pin", preparePinForWrite(pin));
        }
        actions.add(add);
        String payload = SimutJson.stringify(Map.of("users", Map.of("actions", actions)));
        lock.lock();
        try {
            CommitResult dry = commitAll(payload, true, false, false);
            List<String> fatal = new ArrayList<>(dry.rejected());
            fatal.remove("users.pin");
            if (!fatal.isEmpty()) {
                throw new SimutRejectedException(
                    "Permission update rejected in dry run (account left untouched): " + dry.rejected(),
                    dry.rejected(), dry);
            }
            CommitResult res = commitAll(payload, false, false, false);
            if (res.creds().isEmpty()) {
                throw new SimutRejectedException("Permission update rejected: " + res.rejected(), res.rejected(), res);
            }
            IssuedCredential cred = res.creds().get(0);
            adoptIssuedCredentialLocked(cred);
            return new CreatedUser(cred.username(), cred.password(), res.rejected().contains("users.pin"));
        } finally {
            lock.unlock();
        }
    }

    private void adoptIssuedCredentialLocked(IssuedCredential cred) {
        // Exact comparison on purpose, as in changePassword: the firmware finds the account with `!=` (PasswordCheck.h).
        if (cred.username().equals(config.username())) {
            this.currentPassword = cred.password();
            this.token = null;
        }
    }

    /**
     * Reads the identity, health and live sensor readings of the device ({@code GET /api/status}).
     *
     * @return the status of the device
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public DeviceStatus getStatus() {
        HttpResponse<String> resp = executeAuthenticated("GET", "/api/status", null, false);
        if (resp.statusCode() != 200) throw toApiException(resp);
        Map<String, Object> root = SimutJson.parseObject(resp.body());
        Map<String, Object> sys = requireObject(root, "sys");
        List<Object> rawSensors = asList(root.get("sensors"));
        List<LiveReading> readings = new ArrayList<>(rawSensors.size());
        for (Object o : rawSensors) {
            Map<String, Object> m = asMap(o);
            readings.add(new LiveReading(
                asInt(m.get("slot")),
                asInt(m.get("gpio")),
                asStr(m.get("id")),
                asStr(m.get("name")),
                asStr(m.get("type")),
                m.get("val"),
                m.containsKey("hum") ? asDouble(m.get("hum")) : null,
                m.containsKey("press") ? asDouble(m.get("press")) : null,
                calibrationBlocked(m)
            ));
        }
        return new DeviceStatus(
            requireText(sys, "uid"),
            asStr(sys.get("name")),
            asStr(sys.get("ver")),
            asStr(sys.get("env")),
            requireText(sys, "cfg"),
            asStr(sys.get("ip")),
            asLong(sys.get("uptime")),
            asInt(sys.get("pending")),
            asInt(sys.get("ntp")) == 1,
            Collections.unmodifiableList(readings),
            sys.containsKey("mcut") && sys.get("mcut") != null ? asDouble(sys.get("mcut")) : null
        );
    }

    /**
     * Reads detailed identity, pinout, diagnostic, calibration, and channel data for a single active sensor slot
     * via {@code GET /api/status?sensor=<slot>} (firmware {@code v3.2.5-pro} and newer; {@link SensorDetail#totalReadings()}
     * counts successful readings for every sensor family starting in {@code v3.2.6-pro}).
     *
     * <p>Firmware older than {@code v3.2.5-pro} ignores the {@code sensor} query parameter and returns the normal
     * device status snapshot; in that case this method throws {@link SimutException} with a clear message.
     *
     * @param slot the sensor slot index ({@code 0..15} on 16-slot Wi-Fi builds, {@code 0..10} on 11-slot wired
     *     ENC28J60 builds; the device answers 400 for indices {@code >= nslot})
     * @return the detailed sensor status
     * @throws IllegalArgumentException if {@code slot} is outside {@code 0..15}; nothing is sent
     * @throws SimutApiException with status 400 or 404 when the device rejects the slot (including {@code >= nslot}
     *     on 11-slot wired builds) or it is inactive
     * @throws SimutException if the device firmware is older than {@code v3.2.5-pro}, the answer is malformed,
     *     the request fails, or the client is closed
     */
    public SensorDetail getSensorDetail(int slot) {
        requireSlot(slot);
        HttpResponse<String> resp = executeAuthenticated("GET", "/api/status?sensor=" + slot, null, false);
        if (resp.statusCode() != 200) {
            throw toApiException(resp);
        }
        Map<String, Object> root = SimutJson.parseObject(resp.body());
        if (!root.containsKey("ch") && root.containsKey("sys") && root.containsKey("sensors")) {
            throw new SimutException("GET /api/status?sensor=" + slot
                + " is not supported by this device firmware (requires simut-pro v3.2.5-pro or newer)");
        }
        List<PinAssignment> pins = new ArrayList<>();
        for (Object pObj : requireArray(root, "pins")) {
            Map<String, Object> pm = asMap(pObj);
            pins.add(new PinAssignment(asStr(pm.get("l")), requireInt(pm, "g")));
        }
        List<ChannelDetail> channels = new ArrayList<>();
        for (Object cObj : requireArray(root, "ch")) {
            Map<String, Object> cm = asMap(cObj);
            Object rawVal = cm.get("val");
            Object rawUnk = cm.get("raw");
            channels.add(new ChannelDetail(
                asStr(cm.get("k")),
                asStr(cm.get("i18n")),
                asStr(cm.get("u")),
                asInt(cm.get("dec")),
                rawVal == null ? null : asDouble(rawVal),
                rawUnk == null ? null : asDouble(rawUnk),
                asDouble(cm.get("min")),
                asDouble(cm.get("max")),
                asDouble(cm.get("off")),
                asStr(cm.get("cm")),
                calibrationPoints(cm)
            ));
        }
        return new SensorDetail(
            requireInt(root, "slot"),
            asStr(root.get("name")),
            asStr(root.get("id")),
            asStr(root.get("type")),
            asStr(root.get("rom")),
            asLong(root.get("pe")),
            asInt(root.get("ds_res")),
            asStr(root.get("i2c")),
            pins,
            asInt(root.get("err")) == 1,
            asInt(root.get("mis")) == 1,
            asLong(root.get("tot")),
            asInt(root.get("cerr")),
            asInt(root.get("cok")),
            asInt(root.get("buf")),
            asInt(root.get("win")),
            asLong(root.get("int_ms")),
            asLong(root.get("samp_ms")),
            asInt(root.get("hist_min")),
            asLong(root.get("age_ms")),
            asInt(root.get("al")) == 1,
            channels,
            calibrationBlocked(root)
        );
    }

    private static boolean calibrationBlocked(Map<String, Object> data) {
        // Status omits cb for healthy sensors, and older firmware never sends it.
        if (!data.containsKey("cb")) return false;
        return switch (requireInt(data, "cb")) {
            case 0 -> false;
            case 1 -> true;
            default -> throw malformed("cb in 0..1", data.get("cb"));
        };
    }

    private static List<CalibrationPoint> calibrationPoints(Map<String, Object> cm) {
        List<CalibrationPoint> points = new ArrayList<>();
        for (Object ptObj : requireArray(cm, "pts")) {
            List<Object> pair = asList(ptObj);
            if (pair.size() != 2) {
                throw new SimutException("Malformed SIMUT response: expected [raw, ref] calibration point of length 2, got " + pair.size());
            }
            // A missing live value is normal, but a zero in a stored curve is a real calibration anchor.
            points.add(new CalibrationPoint(calibrationNumber(pair.get(0)), calibrationNumber(pair.get(1))));
        }
        return points;
    }

    /**
     * Reads active sensors and calibration curves with {@link SimutPermissions#CALIB}.
     * @return calibration state, including the per-sensor block flag from v3.4.0-pro onward
     * @throws SimutException if the request fails or the device returns malformed data
     */
    public CalibrationSnapshot getCalibration() {
        HttpResponse<String> resp = executeAuthenticated("GET", "/api/calib", null, true);
        if (resp.statusCode() != 200) throw toApiException(resp);
        Map<String, Object> root = SimutJson.parseObject(resp.body());
        List<CalibrationSnapshot.Sensor> sensors = new ArrayList<>();
        for (Object value : requireArray(root, "sensors")) {
            Map<String, Object> sensor = asMap(value);
            List<CalibrationSnapshot.Channel> channels = new ArrayList<>();
            for (Object entry : requireArray(sensor, "channels")) {
                Map<String, Object> c = asMap(entry);
                channels.add(new CalibrationSnapshot.Channel(requireInt(c, "ch"), requireText(c, "key"),
                    stringField(c, "unit"), requireInt(c, "dec"), stringField(c, "label"),
                    calibrationReading(c, "read"), calibrationReading(c, "raw"), calibrationNumber(c.get("offset")),
                    calibrationNumber(c.get("min")), calibrationNumber(c.get("max")), requireText(c, "mode"),
                    calibrationPoints(c)));
            }
            sensors.add(new CalibrationSnapshot.Sensor(requireInt(sensor, "slot"), requireInt(sensor, "gpio"),
                stringField(sensor, "rom"), stringField(sensor, "hwId"), stringField(sensor, "name"),
                sensor.containsKey("blocked") ? booleanField(sensor, "blocked") : null, channels));
        }
        return new CalibrationSnapshot(booleanField(root, "ntp"), wholeNumber(root.get("calibVersion")),
            requireText(root, "picoUID"), sensors);
    }

    private static Double calibrationReading(Map<String, Object> data, String key) {
        Object v = data.get(key);
        return v == null && data.containsKey(key) ? null : calibrationNumber(v);
    }

    private static double calibrationNumber(Object v) {
        if (!(v instanceof Number n)) throw malformed("calibration number", v);
        return n.doubleValue();
    }

    /**
     * Enrolls a blocked sensor in default mode without supplying new curves or references.
     * Requires {@link SimutPermissions#CALIB} and v3.4.0-pro or later. Works without NTP.
     * Check the sensor's calibration requirements before using default readings.
     * @param slot active sensor slot
     * @return calibration version acknowledged by the device
     * @throws IllegalArgumentException for a slot outside 0..15 or inactive
     * @throws SimutException if unsupported, already unblocked or the request fails
     */
    public long enableDefaultCalibration(int slot) {
        requireSlot(slot);
        lock.lock();
        try {
            // Older firmware ignores "default" and inactive slots silently succeed. Check before writing.
            var sensor = getCalibration().sensors().stream().filter(s -> s.slot() == slot).findFirst()
                .orElseThrow(() -> new IllegalArgumentException("Inactive sensor slot " + slot));
            if (sensor.blocked() == null) throw new SimutException("Default calibration requires v3.4.0-pro or newer");
            if (!sensor.blocked()) throw new SimutException("Sensor is already enrolled in calibration");
            String body = SimutJson.stringify(Map.of("sensors", List.of(Map.of("slot", slot, "default", true))));
            HttpResponse<String> resp = executeAuthenticatedJson("/api/calib", body);
            if (resp.statusCode() != 200) throw toApiException(resp);
            Map<String, Object> result = SimutJson.parseObject(resp.body());
            if (!booleanField(result, "ok")) throw new SimutException("Calibration was not accepted");
            return unsignedField(result, "version");
        } finally {
            lock.unlock();
        }
    }

    /**
     * Reads the current account's dashboard layout (v3.3.0-pro+, DASHBOARD).
     * @return the compact layout, empty for the factory layout
     */
    public String getDashboardLayout() {
        return stringField(diagnosticRequest("GET", "/api/dash_layout", null), "layout");
    }

    /**
     * Saves a layout for this account only (v3.3.0-pro+, DASHBOARD).
     * @param layout compact layout such as {@code info,metr/sens;40,60}, or empty to reset
     * @return the layout confirmed by the device
     * @throws SimutApiException if refused, including 400 for invalid panels and 429 for rapid writes
     */
    public String setDashboardLayout(String layout) {
        return stringField(diagnosticRequest("POST", "/api/dash_layout", Map.of("layout", layout)), "layout");
    }

    /**
     * Reads a live terminal without starting it (v3.3.0-pro+, TERMINAL_VIEW).
     * @param channel stream to poll, MEM and FLASH require v3.3.1-pro or later
     * @param since last sequence received, or zero for all buffered entries
     * @return capture state and new entries in sequence order
     */
    public TerminalSnapshot getTerminal(Channel channel, long since) {
        if (since < 0 || since > 0xffff_ffffL) throw new IllegalArgumentException("since must fit uint32");
        String path = "/api/term?ch=" + channel.name().toLowerCase(Locale.ROOT) + "&since=" + since;
        Map<String, Object> data = diagnosticRequest("GET", path, null);
        List<TerminalSnapshot.Entry> items = new ArrayList<>();
        for (Object value : requireArray(data, "items")) {
            Map<String, Object> item = asMap(value);
            long seq = unsignedField(item, "seq");
            items.add(switch (channel) {
                case SYSLOG -> new TerminalSnapshot.Syslog(seq, requireInt(item, "lvl"), stringField(item, "line"));
                case TEL -> new TerminalSnapshot.Telemetry(seq, unsignedField(item, "ep"), unsignedField(item, "up"),
                    stringField(item, "line"), requireText(item, "tr"), booleanField(item, "ok"), requireInt(item, "st"),
                    unsignedField(item, "ms"), unsignedField(item, "plen"), stringField(item, "tgt"),
                    stringField(item, "hdr"), stringField(item, "pay"), httpTrace(item));
                case MEM -> new TerminalSnapshot.Memory(seq, unsignedField(item, "up"), unsignedField(item, "u"),
                    unsignedField(item, "pk"), unsignedField(item, "lb"), requireInt(item, "ch"), unsignedField(item, "tr"),
                    unsignedField(item, "ma"), requireInt(item, "al"), requireInt(item, "fr"), requireInt(item, "fl"),
                    requireInt(item, "pt"), requireInt(item, "pc"));
                case FLASH -> new TerminalSnapshot.Flash(seq, unsignedField(item, "up"), unsignedField(item, "tu"),
                    flashMetrics(item));
            });
        }
        return terminalSnapshot(channel, data, items, monitorSummary(channel, data));
    }

    private static TerminalSnapshot.HttpTrace httpTrace(Map<String, Object> m) {
        if (!m.containsKey("ctx") && !m.containsKey("dnsMs") && !m.containsKey("tcpMs")
                && !m.containsKey("tlsMs") && !m.containsKey("httpMs")) return null;
        return new TerminalSnapshot.HttpTrace(requireInt(m, "ctx"), unsignedField(m, "dnsMs"), unsignedField(m, "tcpMs"),
            unsignedField(m, "tlsMs"), unsignedField(m, "httpMs"));
    }

    private static TerminalSnapshot.FlashMetrics flashMetrics(Map<String, Object> m) {
        return new TerminalSnapshot.FlashMetrics(unsignedField(m, "er"), unsignedField(m, "pr"), unsignedField(m, "eb"),
            unsignedField(m, "pb"), unsignedField(m, "mu"), unsignedField(m, "ov"), unsignedField(m, "ex"),
            requireInt(m, "mt"), requireInt(m, "mo"), unsignedField(m, "mf"));
    }

    private static TerminalSnapshot.Summary monitorSummary(Channel channel, Map<String, Object> data) {
        // A poll can have no new rows and still carry a complete cumulative summary.
        if ((channel != Channel.MEM && channel != Channel.FLASH) || !booleanField(data, "active")) return null;
        Map<String, Object> sum = requireObject(data, "sum");
        if (channel == Channel.MEM) {
            return new TerminalSnapshot.MemorySummary(unsignedField(data, "sram"), unsignedField(data, "stat"),
                unsignedField(data, "htot"), unsignedField(sum, "pk"), unsignedField(sum, "ml"), requireInt(sum, "mf"),
                unsignedField(sum, "fl"), requireInt(sum, "pt"), requireInt(sum, "pc"));
        }
        Map<Integer, Integer> sectors = new LinkedHashMap<>();
        for (Object raw : requireArray(data, "hm")) {
            if (!(raw instanceof List<?> pair) || pair.size() != 2) throw malformed("sector/count pair", raw);
            int sector = narrowToInt(pair.get(0));
            int count = narrowToInt(pair.get(1));
            if (sector < 0 || sector > 255 || count < 1 || count > 255 || sectors.putIfAbsent(sector, count) != null) {
                throw malformed("unique sector and nonzero erase count", raw);
            }
        }
        return new TerminalSnapshot.FlashSummary(unsignedField(data, "fso"), unsignedField(data, "fss"),
            flashMetrics(sum), sectors);
    }

    /**
     * Controls a device-wide diagnostic capture (v3.3.0-pro+, TERMINAL_VIEW).
     * @param channel stream to control, MEM and FLASH require v3.3.1-pro or later
     * @param operation command affecting all sessions, START discards previous entries
     * @param level syslog threshold from 0 to 4, required for LEVEL, optional for syslog START, otherwise null
     * @return capture state after the command, without entries
     */
    public TerminalSnapshot controlTerminal(Channel channel, Operation operation, Integer level) {
        if ((operation == Operation.LEVEL && level == null) || (level != null && (level < 0 || level > 4
                || channel != Channel.SYSLOG || (operation != Operation.START && operation != Operation.LEVEL)))) {
            throw new IllegalArgumentException("lvl must be 0..4 for syslog level or start only");
        }
        Map<String, String> form = new LinkedHashMap<>();
        form.put("ch", channel.name().toLowerCase(Locale.ROOT));
        form.put("op", operation.name().toLowerCase(Locale.ROOT));
        if (level != null) form.put("lvl", level.toString());
        Map<String, Object> data = diagnosticRequest("POST", "/api/term", form);
        if (!form.get("ch").equals(data.get("ch"))) throw new SimutException("Unexpected terminal channel");
        return terminalSnapshot(channel, data, List.of(), null);
    }

    private Map<String, Object> diagnosticRequest(String method, String path, Map<String, String> form) {
        HttpResponse<String> resp = executeAuthenticated(method, path, form, false);
        if (resp.statusCode() != 200) {
            throw toApiException(resp);
        }
        return SimutJson.parseObject(resp.body());
    }

    private static TerminalSnapshot terminalSnapshot(Channel channel, Map<String, Object> data,
            List<TerminalSnapshot.Entry> items, TerminalSnapshot.Summary summary) {
        Integer level = channel == Channel.SYSLOG ? requireInt(data, "lvl") : null;
        if (channel != Channel.SYSLOG && data.containsKey("lvl")) throw new SimutException("Unexpected syslog level");
        return new TerminalSnapshot(channel, booleanField(data, "active"), level, unsignedField(data, "next"),
            unsignedField(data, "dropped"), items, summary);
    }

    private static long unsignedField(Map<String, Object> data, String key) {
        Object value = data.get(key);
        long n = wholeNumber(value);
        if (n < 0 || n > 0xffff_ffffL) throw malformed("uint32 " + key, value);
        return n;
    }

    private static boolean booleanField(Map<String, Object> data, String key) {
        Object value = data.get(key);
        if (!(value instanceof Boolean b)) throw malformed("boolean " + key, value);
        return b;
    }

    private static String stringField(Map<String, Object> data, String key) {
        Object value = data.get(key);
        if (!(value instanceof String s)) throw malformed("string " + key, value);
        return s;
    }

    /**
     * Triggers an immediate telemetry upload via {@code POST /api/action?op=tel_sync}.
     *
     * <p>Starting in firmware {@code v3.2.5-pro}, when Wi-Fi is connected below the {@code -88 dBm} RSSI floor the
     * device answers {@code 503} without {@code Retry-After}
     * ({@code {"ok":false,"error":"low_rssi","rssi":...,"min":-88}}). Because there is no {@code Retry-After} header,
     * this method fails immediately with {@link SimutApiException} (status {@code 503}) instead of retrying.
     *
     * @throws SimutApiException when the device rejects the request (for example 503 {@code low_rssi} or {@code unavailable})
     * @throws SimutException if the request fails, the device answers with another error, or the client is closed
     */
    public void triggerTelemetrySync() {
        HttpResponse<String> resp = executeAuthenticated("POST", "/api/action?op=tel_sync", Collections.emptyMap(), false);
        if (resp.statusCode() != 200) {
            throw toApiException(resp);
        }
    }

    /**
     * Returns all sensor slots (16 on Wi-Fi builds, 11 on wired ENC28J60 builds) merged with live alarm/maintenance
     * state from {@code /api/alarms}.
     * Holds the device lock across both calls so concurrent threads cannot interleave requests.
     *
     * @return the sensor slots, as an unmodifiable list
     * @throws SimutException if a request fails, the device answers with an error or the client is closed
     */
    public List<SimutSensor> listSensors() {
        lock.lock();
        try {
            HttpResponse<String> sensorsResp = executeAuthenticated("GET", "/api/sensors", null, true);
            if (sensorsResp.statusCode() != 200) throw toApiException(sensorsResp);
            HttpResponse<String> alarmsResp = executeAuthenticated("GET", "/api/alarms", null, false);
            if (alarmsResp.statusCode() != 200) throw toApiException(alarmsResp);

            Map<String, Object> sRoot = SimutJson.parseObject(sensorsResp.body());
            Map<Integer, String> typeNames = new LinkedHashMap<>();
            for (Object tObj : asList(sRoot.get("types"))) {
                Map<String, Object> tm = asMap(tObj);
                typeNames.put(asInt(tm.get("t")), asStr(tm.get("n")));
            }

            Map<Integer, Integer> maintBySlot = new LinkedHashMap<>();
            Map<String, Object> aRoot = SimutJson.parseObject(alarmsResp.body());
            for (Object aObj : asList(aRoot.get("sensors"))) {
                Map<String, Object> am = asMap(aObj);
                maintBySlot.put(asInt(am.get("idx")), asInt(am.get("maint")));
            }

            List<SimutSensor> out = new ArrayList<>();
            for (Object slotObj : requireArray(sRoot, "slots")) {
                Map<String, Object> sm = asMap(slotObj);
                int idx = requireInt(sm, "i");
                int typeCode = asInt(sm.get("t"));
                List<Integer> pins = new ArrayList<>();
                for (Object p : asList(sm.get("p"))) {
                    pins.add(asInt(p));
                }
                Map<String, ChannelLimit> limits = new LinkedHashMap<>();
                Map<String, Object> limMap = asMap(sm.get("lim"));
                for (Map.Entry<String, Object> e : limMap.entrySet()) {
                    List<Object> pair = asList(e.getValue());
                    if (pair.size() == 2) {
                        limits.put(e.getKey(), new ChannelLimit(asDouble(pair.get(0)), asDouble(pair.get(1))));
                    }
                }
                out.add(new SimutSensor(
                    idx,
                    asBool(sm.get("a")),
                    typeCode,
                    typeNames.getOrDefault(typeCode, typeCode == 0 ? "NONE" : "UNKNOWN"),
                    Collections.unmodifiableList(pins),
                    asStr(sm.get("rom")),
                    asStr(sm.get("hwId")),
                    asStr(sm.get("name")),
                    asBool(sm.get("al")),
                    Collections.unmodifiableMap(limits),
                    maintBySlot.getOrDefault(idx, 0)
                ));
            }
            return Collections.unmodifiableList(out);
        } finally {
            lock.unlock();
        }
    }

    /**
     * Triggers a GPIO/I2C hardware sensor scan and polls until completion. The scans of one client run one at a
     * time: a second caller waits for the first scan to end and then runs its own. The firmware hands a finished scan
     * to whoever reads it first, so two scans in flight left one thread polling until its timeout. The other calls of
     * the client are not held by the wait.
     *
     * <p>{@code timeout} ({@code null} means 15 s) runs from the moment of the call and covers both the wait for
     * another scan and the polling for the result; the request that starts the scan is not part of it. A caller still
     * waiting when it ends gives up with {@link SimutException} without starting a scan, and one that got its turn
     * polls for what is left. An interrupt ends the wait too: {@link SimutException}, with the interrupt flag kept.
     *
     * <p>A {@code timeout} of zero or below is refused with {@link IllegalArgumentException} before any request:
     * {@code POST /api/action?op=sensor_scan} starts the scan on the board, and a call with no time to read its result would
     * leave that scan running and unread. Once the scan is started, its result is asked for at least once before the
     * timeout is looked at, so a very short positive {@code timeout} (or one that the wait for another scan has used up)
     * still gets the result of a scan that is already done, and a timeout only otherwise.
     *
     * @param timeout how long to wait for another scan and then poll for the result, counted from the call;
     *     {@code null} means 15 s
     * @return the sensors found, as an unmodifiable list that is empty when the scan finds none
     * @throws IllegalArgumentException if {@code timeout} is zero or negative
     * @throws SimutException if the scan does not end within {@code timeout}, the wait is interrupted, a request
     *     fails, the device answers with an error or the client is closed
     */
    public List<ScanFoundSensor> scanSensors(Duration timeout) {
        Duration effective = timeout != null ? timeout : Duration.ofSeconds(15);
        if (effective.isZero() || effective.isNegative()) {
            throw new IllegalArgumentException("Sensor scan timeout must be positive: " + effective);
        }
        long budget = saturatedNanos(effective);
        long entered = System.nanoTime();
        // tryLock, not lock(): lock() waits for as long as the other scan lasts and cannot be interrupted, and the timeout
        // used to begin only once the lock was held, so a call could stay for the other scan AND for its own timeout.
        try {
            if (!scanLock.tryLock(budget, TimeUnit.NANOSECONDS)) {
                throw new SimutException("Sensor scan timed out after " + effective + " waiting for another scan of this client to end");
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("Interrupted while waiting for another sensor scan", e);
        }
        try {
            return scanSensorsLocked(budget - (System.nanoTime() - entered), effective);
        } finally {
            scanLock.unlock();
        }
    }

    /** {@code budget} is what is left of the caller's timeout after the wait for the scan lock, in nanoseconds. */
    private List<ScanFoundSensor> scanSensorsLocked(long budget, Duration effective) {
        HttpResponse<String> start = executeAuthenticated("POST", "/api/action?op=sensor_scan", Collections.emptyMap(), false);
        if (start.statusCode() != 202 && start.statusCode() != 200) {
            throw toApiException(start);
        }
        long start0 = System.nanoTime();
        // The deadline is tested after a poll, not before, as in waitForOnline: the scan is already running on the board, and a
        // budget spent before this point (a tiny timeout, or a wait for the scan lock that used it up) made a test at the top
        // of the loop give up without asking once for the result of the scan it had just started.
        while (true) {
            checkOpen();
            HttpResponse<String> res = executeAuthenticated("POST", "/api/action?op=scan_results", Collections.emptyMap(), false);
            if (res.statusCode() != 200) throw toApiException(res);
            Map<String, Object> m = SimutJson.parseObject(res.body());
            if (!asBool(m.get("scanning"))) {
                List<ScanFoundSensor> found = new ArrayList<>();
                for (Object item : asList(m.get("found"))) {
                    Map<String, Object> fm = asMap(item);
                    found.add(new ScanFoundSensor(
                        asInt(fm.get("pin")),
                        asInt(fm.get("type")),
                        asStr(fm.get("rom")),
                        asStr(fm.get("name")),
                        fm.containsKey("sda") ? asInt(fm.get("sda")) : null,
                        fm.containsKey("scl") ? asInt(fm.get("scl")) : null
                    ));
                }
                return Collections.unmodifiableList(found);
            }
            long left = budget - (System.nanoTime() - start0);
            if (left <= 0) break;
            sleepUnlessClosed(Math.min(TimeUnit.MILLISECONDS.toNanos(100), left));
        }
        throw new SimutException("Sensor scan timed out after " + effective);
    }

    /**
     * Renames one or more sensor slots via {@code POST /api/commit_all} ({@code slots}) without touching {@code hwId}.
     * Note: changing sensor names via {@code slots} reboots the device. On firmware v3.0.4-pro through v3.1.1-pro,
     * paired DS18B20 sensors reload their {@code friendlyName} from {@code /calib.csv} on boot; from v3.2.4-pro on,
     * {@code commit_all} ({@code slots}) also updates {@code /calib.csv} (still rebooting). Use
     * {@link #renameSensorsLive(Map)} ({@code POST /api/calib}, {@code PERM_CALIB}) to rename live without rebooting
     * and persist across reboots on all supported versions.
     *
     * @param namesBySlot the new name of each slot to rename, keyed by slot (0..15); must not be {@code null} or empty
     * @param waitForReboot whether to wait for the device to come back online when the commit reboots it
     * @return the result of the commit; a name the device refuses is listed in {@link CommitResult#rejected()}
     *     and is not thrown
     * @throws IllegalArgumentException if {@code namesBySlot} is null or empty, a slot is outside 0..15 or a name is
     *     not 1 to 31 UTF-8 bytes without control characters, commas, double quotes, backslashes or lone surrogates, or
     *     is one of the {@code commit_all} section names ({@code sys}, {@code slots}, {@code calib}, {@code alarms},
     *     {@code net}, {@code users}); nothing is sent
     * @throws SimutException if the request fails, the device answers with an error, the client is closed or the
     *     device is not back online within {@link SimutConfig#rebootTimeout()}
     */
    public CommitResult renameSensors(Map<Integer, String> namesBySlot, boolean waitForReboot) {
        if (namesBySlot == null || namesBySlot.isEmpty()) {
            throw new IllegalArgumentException("namesBySlot cannot be empty");
        }
        List<Map<String, Object>> edits = new ArrayList<>();
        for (Map.Entry<Integer, String> e : namesBySlot.entrySet()) {
            int slot = e.getKey();
            String name = e.getValue();
            requireSlot(slot);
            validateSensorName(name);
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("i", slot);
            item.put("name", name);
            edits.add(item);
        }
        CommitResult res = commitAll(SimutJson.stringify(Map.of("slots", Map.of("s", edits))), false, false, false);
        if (res.reboot() && waitForReboot) {
            waitForOnline(config.rebootTimeout());
        }
        return res;
    }

    /**
     * Renames one or more active sensor slots live without rebooting via {@code POST /api/calib}
     * (requires {@link SimutPermissions#CALIB} and a synced device clock).
     * Updates both {@code /calib.csv} and {@code SystemConfig} while preserving existing calibration curves,
     * so renames on paired DS18B20 probes survive reboots. Handles the 5 s rate limit ({@code 429}) automatically.
     *
     * <p>A slot with no active sensor is skipped by the firmware (WebManager_Calib.cpp, v3.0.4-pro) and the call still
     * answers 200: nothing is renamed and nothing says so. The SDK does not ask the device first, which would be one more
     * request; check with {@link #listSensors()} ({@link SimutSensor#active()}) which slots hold an active sensor.
     *
     * @param namesBySlot the new name of each slot to rename, keyed by slot (0..15); must not be {@code null} or empty
     * @throws IllegalArgumentException if {@code namesBySlot} is null or empty, a slot is outside 0..15 or a name is
     *     not 1 to 31 UTF-8 bytes without control characters, commas, double quotes, backslashes or lone surrogates, or
     *     is one of the {@code commit_all} section names ({@code sys}, {@code slots}, {@code calib}, {@code alarms},
     *     {@code net}, {@code users}); nothing is sent
     * @throws SimutException if the request fails, the device answers with an error (for example when the account
     *     lacks {@code CALIB} or the device clock is not synced) or the client is closed
     */
    public void renameSensorsLive(Map<Integer, String> namesBySlot) {
        if (namesBySlot == null || namesBySlot.isEmpty()) {
            throw new IllegalArgumentException("namesBySlot cannot be empty");
        }
        List<Map<String, Object>> list = new ArrayList<>(namesBySlot.size());
        for (Map.Entry<Integer, String> e : namesBySlot.entrySet()) {
            int slot = e.getKey();
            String name = e.getValue();
            requireSlot(slot);
            validateSensorName(name);
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("slot", slot);
            item.put("name", name);
            list.add(item);
        }
        String jsonBody = SimutJson.stringify(Map.of("sensors", list));
        HttpResponse<String> resp = executeAuthenticatedJson("/api/calib", jsonBody);
        if (resp.statusCode() != 200) {
            throw toApiException(resp);
        }
    }

    /**
     * Applies live alarm limits, alarm enable flags and maintenance windows (the {@code alarms} section of
     * {@code commit_all}; no reboot).
     *
     * <p>The firmware applies and saves every item it accepts even when it lists others in {@code rejected}
     * (HTTP 200, {@code status "ok"}). A {@link SimutRejectedException} thrown here therefore does NOT mean
     * "nothing changed": {@link SimutRejectedException#getCommitResult()} tells what was applied.
     * A {@code maintSeconds} outside {@code 0..}{@link #MAINT_MAX_SEC} is refused before any request: the
     * firmware would clamp it to the cap, apply it AND report it as rejected. A {@code slot} outside 0..15 is
     * refused the same way: the firmware ignores such an entry with a 200 and nothing in {@code rejected}.
     *
     * <p>So does a slot inside 0..15 with no active sensor: the {@code alarms} section only takes a slot whose sensor is
     * active (WebManager_Commit.cpp, v3.0.4-pro), so its entry answers 200 with nothing applied and nothing in
     * {@code rejected}. The SDK cannot refuse it without asking the device first (one more request); check with
     * {@link #listSensors()} ({@link SimutSensor#active()}) which slots hold an active sensor. The same goes for
     * {@link #setMaintenance(int, int)} and {@link #setAlarmEnabled(int, boolean)}, which call this method.
     *
     * @param updates the changes to apply, each naming its slot; must not be {@code null} or empty
     * @return the result of the commit
     * @throws IllegalArgumentException if {@code updates} is null or empty, a slot is outside 0..15, a
     *     {@code maintSeconds} is outside {@code 0..}{@link #MAINT_MAX_SEC} or a limit cannot be written in 15 digits;
     *     nothing is sent
     * @throws SimutRejectedException if the device rejects any item, while it may still apply the others; see
     *     {@link SimutRejectedException#getCommitResult()}
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public CommitResult updateAlarms(List<AlarmLimitsUpdate> updates) {
        if (updates == null || updates.isEmpty()) {
            throw new IllegalArgumentException("updates cannot be empty");
        }
        for (AlarmLimitsUpdate u : updates) {
            requireSlot(u.slot());
            Integer maint = u.maintSeconds();
            if (maint != null && (maint < 0 || maint > MAINT_MAX_SEC)) {
                throw new IllegalArgumentException(
                    "maintSeconds must be 0.." + MAINT_MAX_SEC + " (0 ends the window): " + maint);
            }
        }
        List<Map<String, Object>> list = new ArrayList<>();
        for (AlarmLimitsUpdate u : updates) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("idx", u.slot());
            if (u.active() != null) m.put("active", u.active());
            if (u.temp() != null) m.put("temp", limitPair(u.temp()));
            if (u.hum() != null) m.put("hum", limitPair(u.hum()));
            if (u.press() != null) m.put("press", limitPair(u.press()));
            if (u.lux() != null) m.put("lux", limitPair(u.lux()));
            if (u.maintSeconds() != null) m.put("maint", u.maintSeconds());
            list.add(m);
        }
        CommitResult res = commitAll(SimutJson.stringify(Map.of("alarms", Map.of("sensors", list))), false, false, false);
        if (!res.rejected().isEmpty()) {
            throw new SimutRejectedException("Alarm update rejected: " + res.rejected(), res.rejected(), res);
        }
        return res;
    }

    /** A sensor slot index, as the firmware's {@code MAX_SENSORS} (16) bounds it. */
    private static void requireSlot(int slot) {
        if (slot < 0 || slot > 15) {
            throw new IllegalArgumentException("Slot out of range (0..15): " + slot);
        }
    }

    /**
     * Opens (above 0, up to {@link #MAINT_MAX_SEC}) or ends (0) the maintenance window of one slot; see
     * {@link #updateAlarms(List)}. A slot with no active sensor is ignored by the firmware with a 200, nothing applied and
     * nothing in {@code rejected}: check with {@link #listSensors()} ({@link SimutSensor#active()}).
     *
     * @param slot the sensor slot, from 0 to 15
     * @param durationSeconds the length of the window in seconds, up to {@link #MAINT_MAX_SEC}, or 0 to end it
     * @return the result of the commit
     * @throws IllegalArgumentException if {@code slot} or {@code durationSeconds} is out of range; nothing is sent
     * @throws SimutRejectedException if the device rejects the update, as in {@link #updateAlarms(List)}
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public CommitResult setMaintenance(int slot, int durationSeconds) {
        return updateAlarms(List.of(AlarmLimitsUpdate.forSlot(slot).maintSeconds(durationSeconds).build()));
    }

    /**
     * Turns the alarms of one slot on or off; see {@link #updateAlarms(List)}. A slot with no active sensor is ignored by the
     * firmware with a 200, nothing applied and nothing in {@code rejected}: check with {@link #listSensors()}
     * ({@link SimutSensor#active()}).
     *
     * @param slot the sensor slot, from 0 to 15
     * @param enabled {@code true} to turn the alarms of the slot on, {@code false} to turn them off
     * @return the result of the commit
     * @throws IllegalArgumentException if {@code slot} is outside 0..15; nothing is sent
     * @throws SimutRejectedException if the device rejects the update, as in {@link #updateAlarms(List)}
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public CommitResult setAlarmEnabled(int slot, boolean enabled) {
        return updateAlarms(List.of(AlarmLimitsUpdate.forSlot(slot).active(enabled).build()));
    }

    /**
     * Fetches status, PIN policy, sensors, and users atomically under the device lock.
     *
     * @return the four readings together
     * @throws SimutException if a request fails, the device answers with an error or the client is closed
     */
    public DeviceSnapshot fetchSnapshot() {
        lock.lock();
        try {
            DeviceStatus status = getStatus();
            PinPolicy policy = getPinPolicy();
            List<SimutSensor> sensors = listSensors();
            List<SimutUser> users = listUsers();
            return new DeviceSnapshot(status, policy, sensors, users);
        } finally {
            lock.unlock();
        }
    }

    private String preparePinForWrite(String pin) {
        try {
            PinPolicy policy = getPinPolicy();
            String normalized = policy.normalizePin(pin);
            if (!policy.isValidPin(normalized)) {
                throw new SimutException("PIN does not match active device PinPolicy: " + policy);
            }
            return normalized;
        } catch (SimutApiException ex) {
            if (ex.getStatusCode() != 403) {
                throw ex;
            }
            // Account holds PERM_USER_MGR without PERM_SYS_CONFIG: the policy cannot be read, so the device enforces
            // it. What the SDK still guarantees is that the PIN cannot be misread on the way (see pinWithoutPolicy).
            return pinWithoutPolicy(pin);
        }
    }

    /**
     * PIN for an account that cannot read {@code /api/config} (403): trimmed and upper-cased, after refusing what no
     * PIN policy accepts and what the firmware would misread. Every PIN of every policy is made of
     * {@code [0-9A-Za-z]} (digits, plus letters in alphanumeric mode), but the firmware reads {@code users.actions}
     * with a cut at the first {@code ]} and each action at the first <code>&#125;</code>, even inside a string
     * (WebManager_Commit.cpp, v3.0.4-pro): in {@link #updateUserPermissions} such a character in the PIN silently drops
     * the {@code add} that follows the {@code del}, with no {@code rejected} entry, and the account is lost. An empty
     * PIN is no better: for the firmware it means "remove the PIN".
     */
    private static String pinWithoutPolicy(String pin) {
        String trimmed = pin.trim();
        if (trimmed.isEmpty()) {
            throw new IllegalArgumentException("PIN is empty: use clearUserPin to remove a PIN");
        }
        for (int i = 0; i < trimmed.length(); i++) {
            char c = trimmed.charAt(i);
            boolean plain = (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
            if (!plain) {
                throw new IllegalArgumentException("PIN contains a character outside [0-9A-Za-z] at index " + i
                    + " (the PIN policy is not readable by an account without SYS_CONFIG)");
            }
        }
        return trimmed.toUpperCase(java.util.Locale.ROOT);
    }

    /**
     * Raw {@code POST /api/commit_all} wrapper.
     *
     * @param payloadJson the {@code _payload} JSON, at most 6144 UTF-8 bytes; must not be {@code null}
     * @param dry whether to only simulate the commit ({@code _dry=1}): the device validates it and writes nothing
     * @param noSave whether to apply the commit in RAM only ({@code _nosave=1}), without saving it
     * @param forceReboot whether to save and force a reboot ({@code _reboot=1}) even if the changes apply live
     * @return the device's answer; fields it refused are in {@link CommitResult#rejected()}, not thrown here
     * @throws IllegalArgumentException if {@code payloadJson} is longer than 6144 UTF-8 bytes; nothing is sent
     * @throws SimutException if the request fails, the device answers with an error or the client is closed
     */
    public CommitResult commitAll(String payloadJson, boolean dry, boolean noSave, boolean forceReboot) {
        Objects.requireNonNull(payloadJson, "payloadJson is required");
        if (payloadJson.getBytes(StandardCharsets.UTF_8).length > 6144) {
            throw new IllegalArgumentException("_payload exceeds 6144 bytes limit");
        }
        Map<String, String> form = new LinkedHashMap<>();
        form.put("_payload", payloadJson);
        if (dry) form.put("_dry", "1");
        if (noSave) form.put("_nosave", "1");
        if (forceReboot) form.put("_reboot", "1");

        HttpResponse<String> resp = executeAuthenticated("POST", "/api/commit_all", form, false);
        if (resp.statusCode() != 200) {
            throw toApiException(resp);
        }
        Map<String, Object> m = SimutJson.parseObject(resp.body());
        boolean reboot = asBool(m.get("reboot"));
        // In a dry run "reboot" means "a real commit would reboot": the device does not restart and the session
        // stays valid, so dropping the token would only cost a needless relogin (~645 ms of password hashing on an RP2040, firmware PasswordCheck.h).
        if (reboot && !dry) {
            this.token = null;
        }
        List<IssuedCredential> creds = new ArrayList<>();
        if (m.containsKey("creds")) {
            for (Object c : asList(m.get("creds"))) {
                Map<String, Object> cm = asMap(c);
                creds.add(new IssuedCredential(asStr(cm.get("u")), asStr(cm.get("p"))));
            }
        }
        return new CommitResult(
            asStr(m.get("status")),
            reboot,
            toStrList(m.get("applied")),
            toStrList(m.get("reboot_for")),
            toStrList(m.get("rejected")),
            Collections.unmodifiableList(creds)
        );
    }

    /**
     * Polls {@code GET /api/login_init} until the device responds HTTP 200 after a reboot. Gives up with
     * {@link SimutException} at the deadline, or at once when the client is closed meanwhile.
     *
     * <p>The device is always probed once, even when {@code timeout} is zero, negative or one nanosecond: the deadline
     * bounds the waiting between probes, not the first one, so a device that is up is never reported as not coming back.
     *
     * @param timeout how long to wait, or {@code null} for {@link SimutConfig#rebootTimeout()}
     * @throws SimutException if the device is not back within {@code timeout}, the wait is interrupted or the client
     *     is closed
     */
    public void waitForOnline(Duration timeout) {
        Duration effective = timeout != null ? timeout : config.rebootTimeout();
        long budget = saturatedNanos(effective);
        long start = System.nanoTime();
        // The deadline is tested after a probe, not before: a test at the top of the loop is already false for a zero or
        // one-nanosecond budget, and the call gave up on a device that was up without sending a single request.
        while (true) {
            checkOpen();
            try {
                HttpRequest req = HttpRequest.newBuilder(uri("/api/login_init"))
                    .timeout(Duration.ofSeconds(3))
                    .GET()
                    .build();
                HttpResponse<String> resp = boundedSend(http, req);
                if (resp.statusCode() == 200) {
                    return;
                }
            } catch (IOException e) {
                // Device is still rebooting
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new SimutException("Interrupted while waiting for device reboot", e);
            }
            // Never past the deadline, and never through Duration.toMillis(), which throws for an enormous interval.
            long left = budget - (System.nanoTime() - start);
            if (left <= 0) break;
            sleepUnlessClosed(Math.min(saturatedNanos(config.rebootPollInterval()), left));
        }
        throw new SimutException("Device did not come back online within " + effective);
    }

    // ── Internal HTTP & Auth plumbing ─────────────────────────────────────────

    private HttpResponse<String> executeAuthenticated(
        String method,
        String path,
        Map<String, String> form,
        boolean sensors403Quirk
    ) {
        lock.lock();
        try {
            if (token == null) {
                loginLocked();
            }
            for (int busyAttempt = 0; ; busyAttempt++) {
                checkOpen();
                HttpResponse<String> resp = sendAuthOnce(method, path, form);
                boolean needsRelogin = resp.statusCode() == 401
                    || (sensors403Quirk && resp.statusCode() == 403 && isSessionExpiredOnPermsLocked());
                if (needsRelogin) {
                    token = null;
                    loginLocked();
                    resp = sendAuthOnce(method, path, form);
                }
                if (resp.statusCode() == 503 && isTransientBusy(resp) && busyAttempt < config.maxBusyRetries()) {
                    sleepUnlessClosed(TimeUnit.SECONDS.toNanos(retrySleepSeconds(resp.headers(), 3)));
                    continue;
                }
                return resp;
            }
        } finally {
            lock.unlock();
        }
    }

    private HttpResponse<String> executeAuthenticatedJson(String path, String jsonBody) {
        lock.lock();
        try {
            if (token == null) {
                loginLocked();
            }
            for (int retry = 0; ; retry++) {
                checkOpen();
                HttpResponse<String> resp = sendJsonOnce(path, jsonBody, token);
                boolean needsRelogin = resp.statusCode() == 401
                    || (resp.statusCode() == 403 && isSessionExpiredOnPermsLocked());
                if (needsRelogin) {
                    token = null;
                    loginLocked();
                    resp = sendJsonOnce(path, jsonBody, token);
                }
                boolean retryable = resp.statusCode() == 429 || (resp.statusCode() == 503 && isTransientBusy(resp));
                if (retryable && retry < config.maxBusyRetries()) {
                    sleepUnlessClosed(TimeUnit.SECONDS.toNanos(retrySleepSeconds(resp.headers(), 5)));
                    continue;
                }
                return resp;
            }
        } finally {
            lock.unlock();
        }
    }

    private HttpResponse<String> sendJsonOnce(String path, String jsonBody, String bearerToken) {
        HttpRequest.Builder b = HttpRequest.newBuilder(uri(path))
            .timeout(config.requestTimeout())
            .header("Content-Type", "application/json; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString(jsonBody, StandardCharsets.UTF_8));
        if (bearerToken != null) {
            b.header("Authorization", "Bearer " + bearerToken);
        }
        try {
            return sendOnceMoreIfClosedUnanswered(http, b.build());
        } catch (IOException e) {
            throw new SimutException("HTTP JSON POST failed for " + path, e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("HTTP JSON POST interrupted for " + path, e);
        }
    }

    private boolean isSessionExpiredOnPermsLocked() {
        HttpResponse<String> perms = sendAuthOnce("GET", "/api/perms", null);
        return perms.statusCode() == 401;
    }

    private HttpResponse<String> sendAuthOnce(String method, String path, Map<String, String> form) {
        if ("POST".equals(method)) {
            return sendForm(path, form != null ? form : Collections.emptyMap(), token);
        }
        HttpRequest.Builder b = HttpRequest.newBuilder(uri(path))
            .timeout(config.requestTimeout())
            .GET();
        if (token != null) {
            b.header("Authorization", "Bearer " + token);
        }
        try {
            return sendOnceMoreIfClosedUnanswered(http, b.build());
        } catch (IOException e) {
            throw new SimutException("HTTP request failed for " + path, e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("HTTP request interrupted for " + path, e);
        }
    }

    private HttpResponse<String> sendForm(String path, Map<String, String> form, String bearerToken) {
        StringBuilder encoded = new StringBuilder();
        boolean first = true;
        for (Map.Entry<String, String> e : form.entrySet()) {
            if (!first) encoded.append('&');
            first = false;
            encoded.append(URLEncoder.encode(e.getKey(), StandardCharsets.UTF_8));
            encoded.append('=');
            encoded.append(URLEncoder.encode(e.getValue(), StandardCharsets.UTF_8));
        }
        HttpRequest.Builder b = HttpRequest.newBuilder(uri(path))
            .timeout(config.requestTimeout())
            .header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
            .POST(HttpRequest.BodyPublishers.ofString(encoded.toString(), StandardCharsets.UTF_8));
        if (bearerToken != null) {
            b.header("Authorization", "Bearer " + bearerToken);
        }
        try {
            return sendOnceMoreIfClosedUnanswered(http, b.build());
        } catch (IOException e) {
            throw new SimutException("HTTP POST failed for " + path, e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("HTTP POST interrupted for " + path, e);
        }
    }

    private String fetchNonceLocked() {
        HttpRequest req = HttpRequest.newBuilder(uri("/api/login_init"))
            .timeout(config.requestTimeout())
            .GET()
            .build();
        try {
            HttpResponse<String> resp = sendOnceMoreIfClosedUnanswered(http, req);
            if (resp.statusCode() != 200) {
                throw new SimutAuthException(resp.statusCode(), 3, parseRetryAfter(resp, 5), "login_init failed: " + excerpt(resp.body()));
            }
            Map<String, Object> m = SimutJson.parseObject(resp.body());
            if (asBool(m.get("locked"))) {
                throw new SimutAuthException(403, 2, asInt(m.get("lockSec")), "Client IP is locked out");
            }
            String serial = asStr(m.get("serial"));
            String expected = expectedSerial;
            if (expected != null && !serial.isEmpty() && !serial.equalsIgnoreCase(expected)) {
                throw new SimutException("The device at " + config.baseUri().getAuthority() + " says it is "
                    + excerpt(serial) + ", not " + excerpt(expected) + ": no password was sent to it");
            }
            return asStr(m.get("nonce"));
        } catch (IOException e) {
            throw new SimutException("Failed to call /api/login_init", e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("Interrupted on /api/login_init", e);
        }
    }

    private boolean loginLocked() {
        checkOpen();
        String nonce = fetchNonceLocked();
        Map<String, String> form = new LinkedHashMap<>();
        form.put("user", config.username());
        form.put("pass", sha256Latin1Hex(currentPassword));
        form.put("nonce", nonce);
        HttpResponse<String> resp = sendForm("/api/login", form, null);
        if (resp.statusCode() != 200) {
            throw parseAuthError(resp);
        }
        String sessToken = extractSessionToken(resp);
        if (sessToken == null || sessToken.isEmpty()) {
            throw new SimutAuthException(200, 0, 0, "Login response missing SIMUTSESS token");
        }
        this.token = sessToken;
        Map<String, Object> body = SimutJson.parseObject(resp.body());
        return !"/force_chpass".equals(asStr(body.get("redirect")));
    }

    private static String extractSessionToken(HttpResponse<String> resp) {
        for (String setCookie : resp.headers().allValues("Set-Cookie")) {
            for (String part : setCookie.split(";")) {
                String trimmed = part.trim();
                if (trimmed.startsWith("SIMUTSESS=")) {
                    return trimmed.substring("SIMUTSESS=".length());
                }
            }
        }
        return null;
    }

    private URI uri(String path) {
        return config.baseUri().resolve(path);
    }

    private static RuntimeException toApiException(HttpResponse<String> resp) {
        int code = resp.statusCode();
        String body = resp.body();
        if (code == 409 && body.contains("/api/force_chpass")) {
            return new SimutPasswordChangeRequiredException("Password change required via /api/force_chpass");
        }
        if (code == 503 && isTransientBusy(resp)) {
            return new SimutBusyException(parseRetryAfter(resp, 5), "Device busy (503): " + excerpt(body));
        }
        return new SimutApiException(code, "SIMUT API error HTTP " + code + ": " + excerpt(body), body);
    }

    private static SimutAuthException parseAuthError(HttpResponse<String> resp) {
        int errCode = 0;
        int lockSec = 0;
        try {
            Map<String, Object> m = SimutJson.parseObject(resp.body());
            if (m.containsKey("err")) errCode = asInt(m.get("err"));
            if (m.containsKey("lockSec")) lockSec = asInt(m.get("lockSec"));
        } catch (RuntimeException ignored) {
        }
        return new SimutAuthException(resp.statusCode(), errCode, lockSec, "Auth failed HTTP " + resp.statusCode() + ": " + excerpt(resp.body()));
    }

    /**
     * The firmware marks every transient 503 ("Display in use" and, from v3.2.4-pro during post-OTA trial hold on
     * Pico 2 W, "Updating — try again shortly." with {@code Retry-After: 60}) with {@code Retry-After}. A 503 without it
     * reports a lasting condition (for example "NTP not synced" on {@code /api/calib}, "no memory" on
     * {@code /api/commit_all}, or, from v3.2.5-pro, "low_rssi" below {@code -88 dBm} on {@code /api/action?op=tel_sync}):
     * retrying it only holds the device lock for {@code maxBusyRetries * 5 s} and then misreports it as busy.
     */
    private static boolean isTransientBusy(HttpResponse<String> resp) {
        return resp.headers().firstValue("Retry-After").isPresent();
    }

    private static int parseRetryAfter(HttpResponse<String> resp, int fallback) {
        return parseRetryAfter(resp.headers(), fallback);
    }

    static int parseRetryAfter(HttpHeaders headers, int fallback) {
        return headers.firstValue("Retry-After").map(v -> {
            try {
                return Math.max(1, Integer.parseInt(v.trim()));
            } catch (NumberFormatException e) {
                return fallback;
            }
        }).orElse(fallback);
    }

    /** How long a busy retry sleeps: the device's {@code Retry-After}, capped at {@link #MAX_RETRY_AFTER_SEC}. */
    static int retrySleepSeconds(HttpHeaders headers, int fallback) {
        return Math.min(MAX_RETRY_AFTER_SEC, parseRetryAfter(headers, fallback));
    }

    /**
     * Section names scanned as raw quoted substrings in {@code commit_all}'s {@code _payload}
     * ({@code commitScanSections}, {@code WebCommitSections.h}): a user or sensor name equal to one of these
     * appears as {@code "<section>"} in the payload and makes the firmware require that section's permission bit.
     */
    private static final Set<String> COMMIT_SECTION_NAMES = Set.of("sys", "slots", "calib", "alarms", "net", "users");

    /**
     * Sensor names as they survive the firmware: 1..31 UTF-8 bytes, none of the characters its {@code sanitizeName}
     * (WebManager_Calib.cpp) rewrites to a space when a name is stored through {@code /api/calib} and when
     * {@code /api/sensors} and {@code /api/status} serve it (a control character, {@code ,}, {@code "} and
     * {@code \}), and no lone surrogate (the UTF-8 form encoding turns it into {@code ?}). The sensor would come
     * back under another name than the one asked, so both paths ({@code slots} of {@code commit_all} and
     * {@code /api/calib}) refuse it. Also refuses the six {@code commit_all} section names ({@link #COMMIT_SECTION_NAMES}).
     */
    static void validateSensorName(String name) {
        if (name == null || name.isEmpty() || name.getBytes(StandardCharsets.UTF_8).length > 31) {
            throw new IllegalArgumentException("Sensor name must be 1..31 UTF-8 bytes");
        }
        // Exact lowercase match on purpose: commitScanSections looks for lowercase "<section>" substrings.
        if (COMMIT_SECTION_NAMES.contains(name)) {
            throw new IllegalArgumentException(
                "Sensor name must not be a commit_all section name (sys, slots, calib, alarms, net, users), "
                    + "which the device reads as that section: " + name);
        }
        for (int i = 0; i < name.length(); i++) {
            char c = name.charAt(i);
            if (c < 0x20 || c == ',' || c == '"' || c == '\\') {
                throw new IllegalArgumentException("Sensor name contains a character the device would change, at index " + i);
            }
            if (isLoneSurrogate(name, i)) {
                throw new IllegalArgumentException("Sensor name contains a lone surrogate at index " + i);
            }
        }
    }

    private static boolean isLoneSurrogate(String s, int i) {
        char c = s.charAt(i);
        if (Character.isHighSurrogate(c)) return i + 1 >= s.length() || !Character.isLowSurrogate(s.charAt(i + 1));
        if (Character.isLowSurrogate(c)) return i == 0 || !Character.isHighSurrogate(s.charAt(i - 1));
        return false;
    }

    /**
     * Sends {@code req}; if the connection died before ANY byte of the answer, sends it once more on a new one.
     *
     * <p>Why: the firmware keeps HTTP/1.1 connections alive (on by default since v2.3.0) but drops one that sat idle
     * for {@code HTTP_MAX_DATA_WAIT} (5 s), or for only 30 ms when another client is waiting
     * (WebServerTemplate.h of framework-arduinopico). A request written into a connection at that instant is never
     * read, and the JDK resends it by itself only for idempotent methods, never for POST. On a Pico W over TLS
     * (2026-12-09) the board closed an idle connection 5045..5046 ms after the answer, and 4 of 32 plain POSTs sent
     * 5.030..5.060 s after an answer failed with "HTTP/1.1 header parser received no bytes"; 32 of 32 through this
     * method answered (SimutBenchHttpsTest and SimutBenchReviewTest measure it again).
     *
     * <p>Only that signature is resent, and only once. An answer cut after its first byte (the device read and ran
     * the request) and a refused connection are never resent. Residual risk: if a handler changed state and then
     * closed the connection without writing a single byte, the request would run twice. No such path is known in
     * firmware v3.0.4-pro: commit_all, force_chpass, login_chpass, action and calib answer before closing or
     * rebooting (WebManager_Commit.cpp answers, then {@code client().stop()} and the reboot).
     */
    static HttpResponse<String> sendOnceMoreIfClosedUnanswered(HttpClient http, HttpRequest req)
        throws IOException, InterruptedException {
        try {
            return boundedSend(http, req);
        } catch (IOException e) {
            if (!closedBeforeAnyAnswerByte(e)) {
                throw e;
            }
            return boundedSend(http, req);
        }
    }

    /**
     * One exchange whose whole answer, headers and body, arrives within the request's timeout and holds at most
     * {@link #MAX_RESPONSE_BYTES}; otherwise the exchange is cancelled, which closes its connection.
     *
     * <p>Why: {@link HttpRequest.Builder#timeout} bounds only the wait for the response headers. A device that sent the
     * headers and 10 bytes of a 200-byte body, then went silent, kept the caller blocked for good, and with it the device
     * lock that every other call and {@link #close()} need (reproduced 2026-12-10: still blocked after 15 s with a 2 s
     * timeout). A timeout here is an {@link HttpTimeoutException}, like the JDK's own one for the headers, so callers that
     * look for it in the cause chain (the Tomcat example answers 504) see both. A request without a timeout gets no
     * deadline. An interrupt cancels the exchange and reaches the caller as {@link InterruptedException}.
     */
    static HttpResponse<String> boundedSend(HttpClient http, HttpRequest req) throws IOException, InterruptedException {
        CompletableFuture<HttpResponse<String>> pending = http.sendAsync(req, cappedUtf8(MAX_RESPONSE_BYTES));
        Optional<Duration> timeout = req.timeout();
        try {
            return timeout.isPresent()
                ? pending.get(saturatedNanos(timeout.get()), TimeUnit.NANOSECONDS)
                : pending.get();
        } catch (TimeoutException e) {
            pending.cancel(true);
            throw new HttpTimeoutException("answer not complete within " + timeout.get() + " (request " + req.method() + " "
                + req.uri().getPath() + ")");
        } catch (InterruptedException e) {
            pending.cancel(true);
            throw e;
        } catch (ExecutionException e) {
            Throwable cause = e.getCause();
            if (cause instanceof IOException io) throw io;
            if (cause instanceof Error err) throw err;
            // The JDK reports some malformed answers with an unchecked exception (a Content-Length of "abc" or past
            // Long.MAX_VALUE gives NumberFormatException): for the caller it is an answer it cannot read, as an
            // IOException, which every call site turns into SimutException.
            throw new IOException("device answer the HTTP client could not read: " + cause, cause);
        }
    }

    /** A UTF-8 body handler that refuses, without buffering it, an answer longer than {@code maxBytes}. */
    static HttpResponse.BodyHandler<String> cappedUtf8(int maxBytes) {
        return info -> {
            OptionalLong declared;
            try {
                declared = info.headers().firstValueAsLong("Content-Length");
            } catch (NumberFormatException e) {
                return new CappedBody(maxBytes, true, "device answer with an invalid Content-Length");
            }
            return new CappedBody(maxBytes, declared.isPresent() && declared.getAsLong() > maxBytes, null);
        };
    }

    /**
     * Collects a body up to {@code max} bytes. A larger declared length fails before reading anything, and a body that
     * streams past the cap cancels the subscription (which closes the connection) as it crosses it.
     */
    private static final class CappedBody implements HttpResponse.BodySubscriber<String> {
        private final int max;
        private final boolean declaredTooLarge;
        /** Why the answer is refused before its body, when it is not its size; null otherwise. */
        private final String refusal;
        private final CompletableFuture<String> body = new CompletableFuture<>();
        private final ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        private Flow.Subscription subscription;
        private long received;

        CappedBody(int max, boolean declaredTooLarge, String refusal) {
            this.max = max;
            this.declaredTooLarge = declaredTooLarge;
            this.refusal = refusal;
        }

        @Override
        public CompletionStage<String> getBody() {
            return body;
        }

        @Override
        public void onSubscribe(Flow.Subscription s) {
            subscription = s;
            if (declaredTooLarge) {
                s.cancel();
                body.completeExceptionally(tooLarge());
                return;
            }
            s.request(Long.MAX_VALUE);
        }

        @Override
        public void onNext(List<ByteBuffer> items) {
            if (body.isDone()) return;
            for (ByteBuffer item : items) {
                received += item.remaining();
                if (received > max) {
                    subscription.cancel();
                    body.completeExceptionally(tooLarge());
                    return;
                }
                byte[] chunk = new byte[item.remaining()];
                item.get(chunk);
                bytes.write(chunk, 0, chunk.length);
            }
        }

        @Override
        public void onError(Throwable t) {
            body.completeExceptionally(t);
        }

        @Override
        public void onComplete() {
            body.complete(bytes.toString(StandardCharsets.UTF_8));
        }

        private IOException tooLarge() {
            return new IOException(refusal != null ? refusal : "device answer larger than " + max + " bytes");
        }
    }

    /**
     * At most {@link #MESSAGE_BODY_CHARS} characters of text that came from a device or a request, with every control
     * character (C0, DEL, C1) shown as {@code ?} and {@code ...} after a cut. Exception messages end up in server logs,
     * and the device decides what it sends: a raw CR/LF forges log lines and an ANSI escape rewrites a terminal. The
     * whole answer stays available where the exception keeps it ({@link SimutApiException#getResponseBody()}).
     */
    static String excerpt(String text) {
        if (text == null) return "";
        int n = Math.min(text.length(), MESSAGE_BODY_CHARS);
        if (n < text.length() && n > 0 && Character.isHighSurrogate(text.charAt(n - 1))) n--;
        StringBuilder out = new StringBuilder(n + 3);
        for (int i = 0; i < n; i++) {
            char c = text.charAt(i);
            out.append(Character.isISOControl(c) ? '?' : c);
        }
        if (n < text.length()) out.append("...");
        return out.toString();
    }

    private static boolean closedBeforeAnyAnswerByte(IOException e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            String msg = t.getMessage();
            if (msg != null && msg.contains("header parser received no bytes")) {
                return true;
            }
        }
        return false;
    }

    /**
     * Nanoseconds of {@code d}, saturated instead of throwing: {@link Duration#toNanos()} overflows past ~292 years,
     * and a deadline written as {@code start + budget} overflows long before that. Callers compare
     * {@code System.nanoTime() - start < budget}, which stays correct for any budget.
     */
    static long saturatedNanos(Duration d) {
        if (d == null || d.isNegative()) {
            return 0L;
        }
        try {
            return d.toNanos();
        } catch (ArithmeticException e) {
            return Long.MAX_VALUE;
        }
    }

    /**
     * Account names as the firmware's {@code isValidName(name, 15)} (SystemDefs_Validate.h) accepts them, after its
     * {@code isspace} trim: 1..15 UTF-8 bytes, no control character, no {@code "} or {@code \}, no lone surrogate. Plus the closing brackets
     * <code>]</code> and <code>&#125;</code>: the firmware's {@code users.actions} reader (WebManager_Commit.cpp,
     * v3.0.4-pro) ends the array at the first <code>]</code> and each action at the first <code>&#125;</code>, even
     * inside a string. In {@link #updateUserPermissions} a
     * {@code ]} in the name silently drops the {@code add} that follows the {@code del}, with no {@code rejected}
     * entry, so the account is deleted and never re-created; the dry run cannot see it, it uses the same reader.
     */
    static void validateUserName(String name) {
        // The firmware trims with isspace (space, \t, \n, \v, \f, \r) and validates what is left; String.trim()
        // would also cut the other C0 controls, which the firmware refuses.
        int from = 0;
        int to = name.length();
        while (from < to && isFirmwareSpace(name.charAt(from))) from++;
        while (to > from && isFirmwareSpace(name.charAt(to - 1))) to--;
        String trimmed = name.substring(from, to);
        if (trimmed.isEmpty() || trimmed.getBytes(StandardCharsets.UTF_8).length > 15) {
            throw new IllegalArgumentException("User name must be 1..15 UTF-8 bytes: " + name);
        }
        // Exact lowercase match on purpose: commitScanSections looks for lowercase "<section>" substrings.
        if (COMMIT_SECTION_NAMES.contains(trimmed)) {
            throw new IllegalArgumentException(
                "User name must not be a commit_all section name (sys, slots, calib, alarms, net, users), "
                    + "which the device reads as that section: " + trimmed);
        }
        for (int i = 0; i < trimmed.length(); i++) {
            char c = trimmed.charAt(i);
            if (c < 0x20 || c == '"' || c == '\\' || c == ']' || c == '}') {
                throw new IllegalArgumentException("User name contains a character the device cannot take at index " + (from + i));
            }
            // A lone surrogate is turned into '?' by the UTF-8 form encoding: the account would get another name.
            if (isLoneSurrogate(trimmed, i)) {
                throw new IllegalArgumentException("User name contains a lone surrogate at index " + (from + i));
            }
        }
    }

    private static boolean isFirmwareSpace(char c) {
        return c == ' ' || (c >= 0x09 && c <= 0x0D);
    }

    /** Hex digits of a SHA-256: the length at which the device reads a password field as the digest itself. */
    private static final int SHA256_HEX_LENGTH = 64;

    /**
     * Client-side copy of the firmware floor {@code passwordPolicyOk} (SystemDefs_Validate.h): at least 8
     * characters, one ASCII letter and one ASCII digit, nothing above U+00FF. The SDK adds one rule of its own:
     * no control characters (C0, DEL or C1), because a password no keyboard can type locks a person out of the
     * web login.
     *
     * <p>Why here: over plain HTTP the SDK only sends {@code SHA-256(password)}, so the firmware can merely check
     * that it received 64 hex chars and cannot enforce the policy; without this check {@code "a"} would be accepted.
     * Over HTTPS the firmware does check, but a rejected {@code /api/login_chpass} also costs an exponential lockout
     * penalty for the caller's IP, so failing here first is cheaper.
     *
     * <p>Latin-1 characters (U+0080..U+00FF) are fine on both transports: over HTTPS they travel as URL-encoded
     * UTF-8 and the firmware's {@code StorageManager::sha256Hex} decodes them back to one Latin-1 byte each before
     * hashing, so the stored hash equals the {@link #sha256Latin1Hex(String)} every later login sends.
     *
     * <p>A second rule of the SDK's own: not exactly 64 characters, and not exactly 64 bytes in UTF-8. Sixty-four is
     * the length of a SHA-256 in hex, and the device takes a field of that length as the digest itself. The login page
     * sends a password field of 64 characters as it is, so that person could not sign in there; the device's own
     * page refuses such a new password from v3.1.0-pro on. And over HTTPS, firmware v3.1.0-pro and newer reads a current password
     * of 64 bytes in {@code /api/login_chpass} as the digest, so a later {@link #changePassword} with it would be
     * refused and cost the lockout penalty.
     */
    static void validateNewPassword(String password) {
        if (password.length() < 8) {
            throw new IllegalArgumentException("New password must have at least 8 characters");
        }
        if (password.length() == SHA256_HEX_LENGTH
                || password.getBytes(StandardCharsets.UTF_8).length == SHA256_HEX_LENGTH) {
            throw new IllegalArgumentException("New password must not have exactly 64 characters or 64 UTF-8 bytes: "
                + "the device reads a field of that length as the password's SHA-256");
        }
        boolean letter = false;
        boolean digit = false;
        for (int i = 0; i < password.length(); i++) {
            char c = password.charAt(i);
            if (Character.isISOControl(c)) {
                throw new IllegalArgumentException("New password contains a control character at index " + i);
            }
            if (c > 0xFF) {
                throw new IllegalArgumentException(
                    "New password contains character outside ISO-8859-1 (U+0000..U+00FF) at index " + i);
            }
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) letter = true;
            else if (c >= '0' && c <= '9') digit = true;
        }
        if (!letter || !digit) {
            throw new IllegalArgumentException("New password must contain at least one ASCII letter and one digit");
        }
    }

    private static List<Object> limitPair(ChannelLimit lim) {
        List<Object> pair = new ArrayList<>(2);
        pair.add(limitOnTheWire(lim.min()));
        pair.add(limitOnTheWire(lim.max()));
        return pair;
    }

    /** How many digits {@code parseFloatStrict()} reads in a limit ({@code PARSE_FLOAT_EXACT_DIGITS}, ParseFloat.h). */
    private static final int FIRMWARE_LIMIT_DIGITS = 15;

    /**
     * An alarm limit in the form the firmware reads. {@code jsonLimitValue()} (WebJsonSlice.h) hands the raw token to
     * {@code parseFloatStrict()} (SystemDefs_Validate.h): a sign, then digits and at most one dot, 15 digits at most, or a
     * 400 "Alarm limit is not a number". {@code Double.toString} writes an exponent below 0.001 and from 1e7 up (5.0E-4) and up
     * to 17 digits (0.1 + 0.2 is 0.30000000000000004). A value whose {@code Double.toString} already fits goes out as it is;
     * any other goes out as the shortest decimal of the float the device keeps, checked to read back as that float. Below
     * 1e-6 a value may need more digits than that, and goes out rounded to 14 decimal places (5e-15 at most).
     *
     * @return the value itself, {@code null} (keeps the bound) or a non-finite value ({@link SimutJson} refuses it) unchanged,
     *         or a {@link BigDecimal} that {@link SimutJson} writes in plain notation
     * @throws IllegalArgumentException when no 15-digit decimal holds the float value (for example from
     *         {@code 1.0000001e15} up — {@code 1e15} itself fits in 15 digits as {@code 999999990000000} — or beyond any float)
     */
    static Object limitOnTheWire(Double value) {
        if (value == null || !Double.isFinite(value) || isFirmwareDecimal(Double.toString(value))) {
            return value;
        }
        float kept = value.floatValue();
        if (!Float.isFinite(kept)) {
            throw new IllegalArgumentException("Alarm limit " + value + " is beyond the float the device keeps");
        }
        // The fewest significant digits that read back as that float through the double strtod makes first (the firmware's
        // parseFloat() is bit-exact against (float) strtod()). Nine always read back: they sit within 5e-9 of the float, and
        // half its step is 3e-8 or more. Whether they fit in 15 digits depends on the size: from 1e-6 to 1e15 they do.
        // Float.toString is not used: its digits changed in JDK 19, and the check that matters is the device's.
        for (int precision = 1; precision <= 9; precision++) {
            BigDecimal candidate = new BigDecimal(kept).round(new MathContext(precision, RoundingMode.HALF_EVEN))
                .stripTrailingZeros();
            String text = candidate.toPlainString();
            if (isFirmwareDecimal(text) && (float) Double.parseDouble(text) == kept) {
                return candidate;
            }
        }
        if (Math.abs(value) < 1) {
            return new BigDecimal(Double.toString(value)).setScale(FIRMWARE_LIMIT_DIGITS - 1, RoundingMode.HALF_EVEN)
                .stripTrailingZeros();
        }
        throw new IllegalArgumentException("Alarm limit " + value + " needs more than the " + FIRMWARE_LIMIT_DIGITS
            + " digits the device reads");
    }

    /** {@code parseFloatStrict()}: an optional sign, then digits and at most one dot, 1 to 15 digits in all. */
    private static boolean isFirmwareDecimal(String token) {
        int start = !token.isEmpty() && (token.charAt(0) == '-' || token.charAt(0) == '+') ? 1 : 0;
        boolean dot = false;
        int digits = 0;
        for (int i = start; i < token.length(); i++) {
            char c = token.charAt(i);
            if (c == '.') {
                if (dot) {
                    return false;
                }
                dot = true;
            } else if (c >= '0' && c <= '9') {
                if (++digits > FIRMWARE_LIMIT_DIGITS) {
                    return false;
                }
            } else {
                return false;
            }
        }
        return digits > 0;
    }

    /**
     * Computes lowercase SHA-256 hex over the Latin-1 (ISO-8859-1) bytes of {@code plain}.
     * Rejects characters above U+00FF (e.g. {@code €} or emoji), matching SIMUT firmware
     * {@code passwordPolicyOk} instead of silently substituting {@code '?'}.
     *
     * @param plain the text to hash; must not be {@code null}
     * @return the 64 lowercase hex digits of the hash
     * @throws IllegalArgumentException if {@code plain} has a character above U+00FF
     */
    public static String sha256Latin1Hex(String plain) {
        Objects.requireNonNull(plain, "plain is required");
        for (int i = 0; i < plain.length(); i++) {
            if (plain.charAt(i) > 0xFF) {
                throw new IllegalArgumentException(
                    "Password contains character outside ISO-8859-1 (U+0000..U+00FF) at index " + i);
            }
        }
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(plain.getBytes(StandardCharsets.ISO_8859_1));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte b : digest) {
                hex.append(Character.forDigit((b >> 4) & 0xF, 16));
                hex.append(Character.forDigit(b & 0xF, 16));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    private void checkOpen() {
        if (closed) {
            throw new SimutException("SimutClient is closed");
        }
    }

    /**
     * Sleeps for {@code nanos}, or less: {@link #close()} wakes it, and it then throws as every call of a closed
     * client does. A plain {@code Thread.sleep} kept the device lock, and {@code close()} behind it, for as long as
     * the device's {@code Retry-After} said.
     */
    private void sleepUnlessClosed(long nanos) {
        try {
            if (closeSignal.await(Math.max(1L, nanos), TimeUnit.NANOSECONDS)) {
                throw new SimutException("SimutClient is closed");
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new SimutException("Interrupted while waiting", e);
        }
    }

    // Device responses are semi-trusted input: a missing or mistyped field must surface as a
    // SimutException (which callers already handle), never as an NPE/ClassCastException.
    @SuppressWarnings("unchecked")
    static Map<String, Object> asMap(Object o) {
        if (o == null) return Collections.emptyMap();
        if (o instanceof Map<?, ?>) return (Map<String, Object>) o;
        throw new SimutException("Malformed SIMUT response: expected JSON object, got " + o.getClass().getSimpleName());
    }

    @SuppressWarnings("unchecked")
    static List<Object> asList(Object o) {
        if (o == null) return Collections.emptyList();
        if (o instanceof List<?>) return (List<Object>) o;
        throw new SimutException("Malformed SIMUT response: expected JSON array, got " + o.getClass().getSimpleName());
    }

    private static String asStr(Object o) {
        return o == null ? "" : String.valueOf(o);
    }

    // Absent numbers stay 0 (optional fields); a value that is present but is not a number is a malformed answer
    // and must surface as SimutException, never as a silent 0 (the user id "7" used to become 0, the admin's id).
    static int asInt(Object o) {
        if (o == null) return 0;
        return narrowToInt(o);
    }

    static long asLong(Object o) {
        if (o == null) return 0L;
        return wholeNumber(o);
    }

    /**
     * The value as a {@code long} when it is a whole number. {@code Number.intValue()} and {@code longValue()} wrap
     * and truncate without a word: the user id 4294967296 became 0 (the admin's id), 7.9 became 7. A fraction, or a
     * value outside the range, is a malformed answer. {@code 7.0} and {@code 1e2} are whole numbers and pass.
     */
    private static long wholeNumber(Object o) {
        if (!(o instanceof Number n)) throw malformed("a number", o);
        if (n instanceof Long || n instanceof Integer || n instanceof Short || n instanceof Byte) return n.longValue();
        double d = n.doubleValue();
        // 2^63 is exact as a double and Long.MAX_VALUE is not, so the upper bound is exclusive.
        if (Double.isNaN(d) || d != Math.rint(d) || d < -0x1p63 || d >= 0x1p63) {
            throw new SimutException("Malformed SIMUT response: expected a whole number, got " + o);
        }
        return (long) d;
    }

    private static int narrowToInt(Object o) {
        long v = wholeNumber(o);
        if (v < Integer.MIN_VALUE || v > Integer.MAX_VALUE) {
            throw new SimutException("Malformed SIMUT response: expected a number within the int range, got " + o);
        }
        return (int) v;
    }

    private static double asDouble(Object o) {
        if (o == null) return 0.0;
        if (o instanceof Number n) return n.doubleValue();
        throw malformed("a number", o);
    }

    /**
     * Fields without which an answer must not be used. An empty {@code {}} used to become a status with
     * {@code uid=""} and {@code cfgCrc=""} that the registry handed to {@code onUpdated} as if it were the device's
     * state, overwriting the server's copy with blanks.
     */
    private static Map<String, Object> requireObject(Map<String, Object> parent, String key) {
        Object o = parent.get(key);
        if (!(o instanceof Map<?, ?>)) throw malformed("object \"" + key + "\"", o);
        return asMap(o);
    }

    private static List<Object> requireArray(Map<String, Object> parent, String key) {
        Object o = parent.get(key);
        if (!(o instanceof List<?>)) throw malformed("array \"" + key + "\"", o);
        return asList(o);
    }

    private static String requireText(Map<String, Object> parent, String key) {
        Object o = parent.get(key);
        if (!(o instanceof String str) || str.isEmpty()) throw malformed("non-empty string \"" + key + "\"", o);
        return str;
    }

    private static int requireInt(Map<String, Object> parent, String key) {
        Object o = parent.get(key);
        if (!(o instanceof Number)) throw malformed("number \"" + key + "\"", o);
        return narrowToInt(o);
    }

    private static SimutException malformed(String expected, Object got) {
        return new SimutException("Malformed SIMUT response: expected " + expected + ", got "
            + (got == null ? "nothing" : got.getClass().getSimpleName()));
    }

    private static boolean asBool(Object o) {
        return Boolean.TRUE.equals(o);
    }

    private static List<String> toStrList(Object o) {
        if (!(o instanceof List<?> raw)) return List.of();
        List<String> out = new ArrayList<>(raw.size());
        for (Object item : raw) {
            out.add(String.valueOf(item));
        }
        return Collections.unmodifiableList(out);
    }
}
