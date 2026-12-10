package io.github.angelointj.simut;

import com.sun.net.httpserver.HttpServer;
import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.model.SimutConfig;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;

/**
 * What the client does when a device (or whoever answers at its address) misbehaves at the HTTP level: a body that
 * stalls, an endless body, a huge declared length, and text that should not reach a server log as it is.
 *
 * <p>Every case failed on the code before the bounded exchange (2026-12-10): the stalled body and the huge declared
 * length kept the caller blocked past the watchdog, the endless body was buffered whole, and the messages carried the
 * device's body verbatim. Each case runs under its own watchdog and the suite reports every case before failing, so a
 * run against an older JAR shows which ones fail. The size cap is read by reflection, so the suite compiles against a
 * JAR that does not have it.
 */
public final class SimutTransportLimitsTest {

    private static final Duration TIMEOUT = Duration.ofSeconds(1);
    private static final long WATCHDOG_SEC = 20;

    private interface Case {
        void run() throws Exception;
    }

    public static void main(String[] args) throws Exception {
        List<String> failures = new ArrayList<>();
        run("stalled body ends at the request timeout, and the next caller and close() go on", SimutTransportLimitsTest::stalledBody, failures);
        run("endless chunked body is cut at the size cap", SimutTransportLimitsTest::endlessBody, failures);
        run("declared length above the cap is refused before the body", SimutTransportLimitsTest::hugeDeclaredLength, failures);
        run("exactly the cap is read; one byte more is refused", SimutTransportLimitsTest::capBoundary, failures);
        run("exception messages keep 200 clean characters of the device body", SimutTransportLimitsTest::cleanMessages, failures);
        run("a malformed Content-Length is a SimutException, not a NumberFormatException", SimutTransportLimitsTest::malformedLength, failures);
        run("after a cut (size or deadline) the next request gets a fresh connection and works", SimutTransportLimitsTest::freshConnectionAfterCut, failures);
        if (!failures.isEmpty()) {
            System.err.println("FAILED " + failures.size() + " transport limit case(s):");
            failures.forEach(f -> System.err.println("  - " + f));
            System.exit(1);
        }
        System.out.println("ALL JAVA TRANSPORT LIMIT TESTS PASSED.");
    }

    private static void run(String name, Case body, List<String> failures) {
        ExecutorService one = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "transport-case");
            t.setDaemon(true);
            return t;
        });
        Future<?> done = one.submit(() -> {
            body.run();
            return null;
        });
        try {
            done.get(WATCHDOG_SEC, TimeUnit.SECONDS);
            System.out.println("OK   " + name);
        } catch (java.util.concurrent.TimeoutException e) {
            done.cancel(true);
            failures.add(name + ": still running after " + WATCHDOG_SEC + " s");
            System.out.println("FAIL " + name + " (hung)");
        } catch (Exception e) {
            Throwable cause = e.getCause() != null ? e.getCause() : e;
            failures.add(name + ": " + cause);
            System.out.println("FAIL " + name + ": " + cause);
        } finally {
            one.shutdownNow();
        }
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static SimutConfig config(int port, String password) {
        SimutConfig base = SimutConfig.http("127.0.0.1", port, "servidor", password);
        return new SimutConfig(base.baseUri(), base.username(), base.password(), TIMEOUT, 0,
            base.rebootPollInterval(), base.rebootTimeout());
    }

    private static boolean causeChainHas(Throwable t, Class<? extends Throwable> type, String text) {
        for (Throwable c = t; c != null; c = c.getCause()) {
            if (type.isInstance(c) && (text == null || String.valueOf(c.getMessage()).contains(text))) return true;
        }
        return false;
    }

    // ── A raw fake device: reads the request head, then answers the way a broken or hostile device would ───────────

    private static final class RawDevice implements AutoCloseable {
        private final ServerSocket server;
        private final List<Socket> open = new CopyOnWriteArrayList<>();
        private final Thread acceptor;

        RawDevice(Function<Socket, Runnable> answer) throws IOException {
            server = new ServerSocket(0, 50, InetAddress.getLoopbackAddress());
            acceptor = new Thread(() -> {
                while (!server.isClosed()) {
                    try {
                        Socket s = server.accept();
                        open.add(s);
                        Thread worker = new Thread(answer.apply(s), "raw-device-conn");
                        worker.setDaemon(true);
                        worker.start();
                    } catch (IOException e) {
                        return;
                    }
                }
            }, "raw-device");
            acceptor.setDaemon(true);
            acceptor.start();
        }

        int port() {
            return server.getLocalPort();
        }

        @Override
        public void close() throws IOException {
            server.close();
            for (Socket s : open) s.close();
        }
    }

    /** Reads up to the blank line that ends the request head (the last four bytes are CR LF CR LF). */
    private static void readHead(InputStream in) throws IOException {
        int last4 = 0;
        while (last4 != 0x0D0A0D0A) {
            int b = in.read();
            if (b < 0) throw new IOException("client closed before the end of the request head");
            last4 = (last4 << 8) | b;
        }
    }

    private static Runnable stallAfter(Socket s, String head, String firstBytes) {
        return () -> {
            try (s) {
                readHead(s.getInputStream());
                OutputStream out = s.getOutputStream();
                out.write((head + firstBytes).getBytes(StandardCharsets.US_ASCII));
                out.flush();
                Thread.sleep(60_000);
            } catch (IOException | InterruptedException ignored) {
            }
        };
    }

    private static void stalledBody() throws Exception {
        String head = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 200\r\n\r\n";
        try (RawDevice device = new RawDevice(s -> stallAfter(s, head, "{\"nonce\":\""))) {
            // Not try-with-resources: the case measures close() itself (a second close() is a no-op).
            SimutClient client = new SimutClient(config(device.port(), "servidor1234"));
            try {
                stalledBodyCallsAndClose(client);
            } finally {
                client.close();
            }
        }
    }

    private static void stalledBodyCallsAndClose(SimutClient client) throws Exception {
        ExecutorService callers = Executors.newFixedThreadPool(2);
        try {
            long t0 = System.nanoTime();
            Future<Throwable> first = callers.submit(() -> failureOf(client::getStatus));
            Thread.sleep(100);
            Future<Throwable> second = callers.submit(() -> failureOf(client::getStatus));
            Throwable e1 = first.get(TIMEOUT.toMillis() + 1500, TimeUnit.MILLISECONDS);
            long firstMs = (System.nanoTime() - t0) / 1_000_000;
            check(e1 instanceof SimutException, "first caller: expected SimutException, got " + e1);
            check(causeChainHas(e1, HttpTimeoutException.class, null), "first caller: no HttpTimeoutException in " + e1);
            Throwable e2 = second.get(2 * TIMEOUT.toMillis() + 2000, TimeUnit.MILLISECONDS);
            check(e2 instanceof SimutException, "second caller: expected SimutException, got " + e2);
            check(firstMs < TIMEOUT.toMillis() + 1500, "first caller took " + firstMs + " ms");
        } finally {
            callers.shutdownNow();
        }
        long c0 = System.nanoTime();
        client.close();
        long closeMs = (System.nanoTime() - c0) / 1_000_000;
        check(closeMs < 2000, "close() took " + closeMs + " ms");
    }

    private static Throwable failureOf(Runnable call) {
        try {
            call.run();
            return null;
        } catch (Throwable t) {
            return t;
        }
    }

    private static void endlessBody() throws Exception {
        try (RawDevice device = new RawDevice(s -> () -> {
                try (s) {
                    readHead(s.getInputStream());
                    OutputStream out = s.getOutputStream();
                    out.write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
                        .getBytes(StandardCharsets.US_ASCII));
                    byte[] chunk = ("1000\r\n" + "x".repeat(4096) + "\r\n").getBytes(StandardCharsets.US_ASCII);
                    // 64 MiB at most, then silence: an old client that buffers everything never sees an end.
                    for (int i = 0; i < 16_384; i++) out.write(chunk);
                    out.flush();
                    Thread.sleep(60_000);
                } catch (IOException | InterruptedException ignored) {
                }
            });
             SimutClient client = new SimutClient(config(device.port(), "servidor1234"))) {
            long t0 = System.nanoTime();
            Throwable e = failureOf(client::getStatus);
            long ms = (System.nanoTime() - t0) / 1_000_000;
            check(e instanceof SimutException, "expected SimutException, got " + e);
            check(causeChainHas(e, IOException.class, "larger than"), "no size-cap failure in " + e);
            check(ms < 5000, "took " + ms + " ms");
        }
    }

    private static void hugeDeclaredLength() throws Exception {
        String head = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 4000000000\r\n\r\n";
        try (RawDevice device = new RawDevice(s -> stallAfter(s, head, ""));
             SimutClient client = new SimutClient(config(device.port(), "servidor1234"))) {
            long t0 = System.nanoTime();
            Throwable e = failureOf(client::getStatus);
            long ms = (System.nanoTime() - t0) / 1_000_000;
            check(e instanceof SimutException, "expected SimutException, got " + e);
            check(causeChainHas(e, IOException.class, "larger than"), "no size-cap failure in " + e);
            check(ms < TIMEOUT.toMillis(), "refused after " + ms + " ms: the cap must not wait for the timeout");
        }
    }

    private static void malformedLength() throws Exception {
        for (String length : new String[] {"abc", "99999999999999999999"}) {
            String head = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + length + "\r\n\r\n";
            try (RawDevice device = new RawDevice(s -> stallAfter(s, head, "{}"));
                 SimutClient client = new SimutClient(config(device.port(), "servidor1234"))) {
                Throwable e = failureOf(client::getStatus);
                check(e instanceof SimutException, "Content-Length " + length + ": expected SimutException, got " + e);
            }
        }
    }

    /** A device that answers /small with "ok" and streams an endless body to /big; it counts the connections it accepts. */
    private static final class TwoPathDevice implements AutoCloseable {
        final java.util.concurrent.atomic.AtomicInteger connections = new java.util.concurrent.atomic.AtomicInteger();
        final RawDevice raw;

        TwoPathDevice() throws IOException {
            raw = new RawDevice(s -> () -> {
                connections.incrementAndGet();
                try (s) {
                    InputStream in = s.getInputStream();
                    OutputStream out = s.getOutputStream();
                    while (true) {
                        String line = requestLine(in);
                        if (line == null) return;
                        if (line.contains(" /big ")) {
                            out.write("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                            byte[] chunk = ("1000\r\n" + "y".repeat(4096) + "\r\n").getBytes(StandardCharsets.US_ASCII);
                            for (int i = 0; i < 16_384; i++) out.write(chunk);
                            return;
                        }
                        if (line.contains(" /stall ")) {
                            out.write("HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\npartial".getBytes(StandardCharsets.US_ASCII));
                            out.flush();
                            Thread.sleep(60_000);
                            return;
                        }
                        out.write("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok".getBytes(StandardCharsets.US_ASCII));
                        out.flush();
                    }
                } catch (IOException | InterruptedException ignored) {
                }
            });
        }

        @Override
        public void close() throws IOException {
            raw.close();
        }
    }

    /** The request line of the next request on the connection, after reading its whole head; null at end of stream. */
    private static String requestLine(InputStream in) throws IOException {
        StringBuilder head = new StringBuilder();
        int last4 = 0;
        while (last4 != 0x0D0A0D0A) {
            int b = in.read();
            if (b < 0) return null;
            head.append((char) b);
            last4 = (last4 << 8) | b;
        }
        return head.substring(0, head.indexOf("\r\n"));
    }

    private static void freshConnectionAfterCut() throws Exception {
        Method send = SimutClient.class.getDeclaredMethod("boundedSend", HttpClient.class, HttpRequest.class);
        try (TwoPathDevice device = new TwoPathDevice()) {
            HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
            URI base = URI.create("http://127.0.0.1:" + device.raw.port());
            HttpRequest small = HttpRequest.newBuilder(base.resolve("/small")).timeout(Duration.ofSeconds(5)).build();
            for (String cut : new String[] {"/big", "/stall"}) {
                @SuppressWarnings("unchecked")
                HttpResponse<String> warm = (HttpResponse<String>) send.invoke(null, http, small);
                check("ok".equals(warm.body()), "warm-up answer: " + warm.body());
                int before = device.connections.get();
                HttpRequest bad = HttpRequest.newBuilder(base.resolve(cut)).timeout(TIMEOUT).build();
                try {
                    send.invoke(null, http, bad);
                    throw new AssertionError(cut + " was read whole");
                } catch (InvocationTargetException expected) {
                    check(expected.getCause() instanceof IOException, cut + ": " + expected.getCause());
                }
                @SuppressWarnings("unchecked")
                HttpResponse<String> after = (HttpResponse<String>) send.invoke(null, http, small);
                check(after.statusCode() == 200 && "ok".equals(after.body()), "after " + cut + ": HTTP " + after.statusCode() + " " + after.body());
                check(device.connections.get() > before, "after " + cut + " the next request reused the connection that was cut");
            }
        }
    }

    // ── The cap's edge, through the package-private exchange (looked up by reflection) ──────────────────────────────

    private static void capBoundary() throws Exception {
        int cap = SimutClient.class.getDeclaredField("MAX_RESPONSE_BYTES").getInt(null);
        Method send = SimutClient.class.getDeclaredMethod("boundedSend", HttpClient.class, HttpRequest.class);
        HttpServer server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        for (int size : new int[] {cap, cap + 1}) {
            byte[] body = new byte[size];
            java.util.Arrays.fill(body, (byte) 'a');
            server.createContext("/len" + size, x -> {
                x.sendResponseHeaders(200, body.length);
                try (OutputStream out = x.getResponseBody()) {
                    out.write(body);
                }
            });
        }
        server.start();
        // Not try-with-resources: HttpClient is AutoCloseable only from Java 21, and the tests compile for 17.
        HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        try {
            URI base = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
            HttpRequest atCap = HttpRequest.newBuilder(base.resolve("/len" + cap)).timeout(Duration.ofSeconds(5)).build();
            @SuppressWarnings("unchecked")
            HttpResponse<String> ok = (HttpResponse<String>) send.invoke(null, http, atCap);
            check(ok.body().length() == cap, "the cap itself was not read whole: " + ok.body().length());
            HttpRequest overCap = HttpRequest.newBuilder(base.resolve("/len" + (cap + 1))).timeout(Duration.ofSeconds(5)).build();
            try {
                send.invoke(null, http, overCap);
                throw new AssertionError("an answer one byte over the cap was read");
            } catch (InvocationTargetException e) {
                check(causeChainHas(e.getCause(), IOException.class, "larger than"), "wrong failure: " + e.getCause());
            }
        } finally {
            server.stop(0);
        }
    }

    // ── Messages: the device decides what its body says ─────────────────────────────────────────────────────────────

    private static final String HOSTILE = ("line one\r\nX-Forged: yes\u001b[31m red \u0085 C1 \u007f DEL ").repeat(200);

    private static HttpServer loginDevice(int statusCode, boolean retryAfter, boolean failLogin) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.createContext("/api/login_init", x -> reply(x, 200,
            "{\"nonce\":\"0123456789abcdef0123456789abcdef\",\"locked\":false,\"lockSec\":0,\"name\":\"fake\",\"serial\":\"FAKE000000000001\"}"));
        server.createContext("/api/login", x -> {
            if (failLogin) {
                reply(x, 401, HOSTILE);
                return;
            }
            x.getResponseHeaders().add("Set-Cookie", "SIMUTSESS=tok123; Path=/; HttpOnly");
            reply(x, 200, "{\"ok\":true,\"redirect\":\"/\"}");
        });
        server.createContext("/api/status", x -> {
            if (retryAfter) x.getResponseHeaders().add("Retry-After", "1");
            reply(x, statusCode, HOSTILE);
        });
        server.createContext("/logout", x -> reply(x, 204, ""));
        server.start();
        return server;
    }

    private static void reply(com.sun.net.httpserver.HttpExchange x, int code, String body) throws IOException {
        x.getRequestBody().readAllBytes();
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        x.sendResponseHeaders(code, bytes.length == 0 ? -1 : bytes.length);
        try (OutputStream out = x.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static void checkClean(String message, String prefix) {
        check(message.startsWith(prefix), "message does not start with '" + prefix + "': " + message.substring(0, Math.min(80, message.length())));
        int bodyChars = message.length() - prefix.length();
        check(bodyChars <= 203, "message keeps " + bodyChars + " characters of the body");
        for (int i = 0; i < message.length(); i++) {
            check(!Character.isISOControl(message.charAt(i)), "control character U+" + Integer.toHexString(message.charAt(i)) + " in the message");
        }
    }

    private static void cleanMessages() throws Exception {
        HttpServer api = loginDevice(500, false, false);
        try (SimutClient client = new SimutClient(config(api.getAddress().getPort(), "servidor1234"))) {
            Throwable e = failureOf(client::getStatus);
            check(e instanceof SimutApiException, "500: expected SimutApiException, got " + e);
            checkClean(e.getMessage(), "SIMUT API error HTTP 500: ");
            check(HOSTILE.equals(((SimutApiException) e).getResponseBody()), "getResponseBody() lost the whole body");
        } finally {
            api.stop(0);
        }
        HttpServer busy = loginDevice(503, true, false);
        try (SimutClient client = new SimutClient(config(busy.getAddress().getPort(), "servidor1234"))) {
            Throwable e = failureOf(client::getStatus);
            check(e instanceof SimutBusyException, "503: expected SimutBusyException, got " + e);
            checkClean(e.getMessage(), "Device busy (503): ");
        } finally {
            busy.stop(0);
        }
        HttpServer auth = loginDevice(200, false, true);
        try (SimutClient client = new SimutClient(config(auth.getAddress().getPort(), "wrong-password1"))) {
            Throwable e = failureOf(client::getStatus);
            check(e instanceof SimutAuthException, "401: expected SimutAuthException, got " + e);
            checkClean(e.getMessage(), "Auth failed HTTP 401: ");
        } finally {
            auth.stop(0);
        }
    }
}
