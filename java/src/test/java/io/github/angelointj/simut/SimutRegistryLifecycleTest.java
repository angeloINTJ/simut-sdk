package io.github.angelointj.simut;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.angelointj.simut.model.SimutConfig;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Lifecycle and identity of the registry's clients: how long an undeploy takes when devices went off the network, which
 * board a client agrees to log in to, and which HttpClient it accepts.
 *
 * <p>Every case failed on the code before these changes (2026-12-10): close() logged out one device at a time with the
 * full request timeout each, a client logged in to whatever board answered at the address, and a caller's HttpClient
 * that follows redirects was accepted. Each case runs under its own watchdog and the suite reports every case before
 * failing, so a run against an older JAR shows which ones fail.
 */
public final class SimutRegistryLifecycleTest {

    private static final long WATCHDOG_SEC = 40;

    private interface Case {
        void run() throws Exception;
    }

    public static void main(String[] args) throws Exception {
        List<String> failures = new ArrayList<>();
        run("registry.close() with 50 devices that never answer the logout takes one logout timeout, not 50", SimutRegistryLifecycleTest::closeManyDeadDevices, failures);
        run("a logout that never answers costs at most the logout timeout", SimutRegistryLifecycleTest::logoutTimeout, failures);
        run("registry.close() keeps its budget while a call holds the device", SimutRegistryLifecycleTest::closeWhileACallHoldsTheDevice, failures);
        run("a board that says another serial gets no password", SimutRegistryLifecycleTest::otherSerialRefused, failures);
        run("the same serial in other letter case, or none at all, logs in", SimutRegistryLifecycleTest::sameOrNoSerialLogsIn, failures);
        run("an HttpClient that follows redirects is refused", SimutRegistryLifecycleTest::redirectsRefused, failures);
        run("remove(uid) closes the removed client", SimutRegistryLifecycleTest::removeClosesClient, failures);
        run("register(uid) closes the replaced client", SimutRegistryLifecycleTest::registerClosesReplacedClient, failures);
        run("close() shuts down the registry-owned executor", SimutRegistryLifecycleTest::closeShutsDownOwnedExecutor, failures);
        if (!failures.isEmpty()) {
            System.err.println("FAILED " + failures.size() + " registry lifecycle case(s):");
            failures.forEach(f -> System.err.println("  - " + f));
            System.exit(1);
        }
        System.out.println("ALL JAVA REGISTRY LIFECYCLE TESTS PASSED.");
    }

    private static void run(String name, Case body, List<String> failures) {
        ExecutorService one = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "lifecycle-case");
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

    /** A device that logs in normally and announces {@code serial} (none when null); its logout never answers. */
    private static final class Device implements AutoCloseable {
        final HttpServer server;
        final AtomicInteger logins = new AtomicInteger();
        final AtomicInteger logouts = new AtomicInteger();
        final CountDownLatch release = new CountDownLatch(1);

        Device(String serial) throws IOException {
            server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
            server.setExecutor(Executors.newCachedThreadPool(r -> {
                Thread t = new Thread(r, "lifecycle-device");
                t.setDaemon(true);
                return t;
            }));
            String serialField = serial == null ? "" : ",\"name\":\"fake\",\"serial\":\"" + serial + "\"";
            server.createContext("/api/login_init", x -> reply(x, 200,
                "{\"nonce\":\"0123456789abcdef0123456789abcdef\",\"locked\":false,\"lockSec\":0" + serialField + "}"));
            server.createContext("/api/login", x -> {
                logins.incrementAndGet();
                x.getResponseHeaders().add("Set-Cookie", "SIMUTSESS=tok" + logins.get() + "; Path=/; HttpOnly");
                reply(x, 200, "{\"ok\":true,\"redirect\":\"/\"}");
            });
            server.createContext("/logout", x -> {
                logouts.incrementAndGet();
                try {
                    release.await(60, TimeUnit.SECONDS); // off the network: the logout is never answered
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
                reply(x, 204, "");
            });
            server.start();
        }

        SimutConfig config() {
            return SimutConfig.http("127.0.0.1", server.getAddress().getPort(), "servidor", "servidor1234");
        }

        @Override
        public void close() {
            release.countDown();
            server.stop(0);
        }
    }

    private static void reply(HttpExchange x, int code, String body) throws IOException {
        x.getRequestBody().readAllBytes();
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        x.sendResponseHeaders(code, bytes.length == 0 ? -1 : bytes.length);
        try (OutputStream out = x.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static void closeManyDeadDevices() throws Exception {
        List<Device> devices = new ArrayList<>();
        try {
            SimutClientRegistry registry = new SimutClientRegistry();
            for (int i = 0; i < 50; i++) {
                String uid = String.format("DEAD%012d", i);
                Device d = new Device(uid);
                devices.add(d);
                check(registry.register(uid, d.config()).login(), "device " + i + " did not log in");
            }
            long t0 = System.nanoTime();
            registry.close();
            long ms = (System.nanoTime() - t0) / 1_000_000;
            int asked = devices.stream().mapToInt(d -> d.logouts.get()).sum();
            check(ms < 8000, "close() took " + ms + " ms for 50 devices that never answer (the default request timeout is 10 s)");
            check(asked == 50, "every device must have been asked to log out, asked=" + asked);
            System.out.println("     registry.close() with 50 devices that never answer the logout: " + ms + " ms");
        } finally {
            devices.forEach(Device::close);
        }
    }

    private static void logoutTimeout() throws Exception {
        try (Device d = new Device("SIMU000000000001")) {
            SimutClient client = new SimutClient(d.config()); // default request timeout: 10 s
            check(client.login(), "did not log in");
            long t0 = System.nanoTime();
            client.close();
            long ms = (System.nanoTime() - t0) / 1_000_000;
            check(ms < 5000, "close() waited " + ms + " ms for a logout that never answers");
            System.out.println("     client.close() with a logout that never answers: " + ms + " ms");
        }
    }

    private static void closeWhileACallHoldsTheDevice() throws Exception {
        try (Device d = new Device("SIMU000000000001")) {
            // /api/status never answers: a getStatus() holds the device lock for its whole 10 s request timeout.
            d.server.createContext("/api/status", x -> {
                try {
                    d.release.await(60, TimeUnit.SECONDS);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
                reply(x, 200, "{}");
            });
            SimutClientRegistry registry = new SimutClientRegistry();
            SimutClient client = registry.register("SIMU000000000001", d.config());
            check(client.login(), "did not log in");
            Thread caller = new Thread(() -> {
                try {
                    client.getStatus();
                } catch (RuntimeException expected) {
                    // the registry's close() ends this call
                }
            }, "holds-the-device");
            caller.setDaemon(true);
            caller.start();
            Thread.sleep(300); // the call is now waiting for /api/status, with the lock
            long t0 = System.nanoTime();
            registry.close();
            long ms = (System.nanoTime() - t0) / 1_000_000;
            System.out.println("     registry.close() while a call holds the device: " + ms + " ms");
            check(ms < 6500, "close() took " + ms + " ms: past its budget of one logout timeout plus 2 s");
        }
    }

    private static void otherSerialRefused() throws Exception {
        try (Device d = new Device("OTHER00000000001"); SimutClientRegistry registry = new SimutClientRegistry()) {
            SimutClient client = registry.register("SIMU000000000001", d.config());
            try {
                client.login();
                throw new AssertionError("logged in to a board that says it is OTHER00000000001");
            } catch (SimutException e) {
                check(e.getMessage().contains("OTHER00000000001") && e.getMessage().contains("SIMU000000000001"),
                    "the message must name both serials: " + e.getMessage());
            }
            check(d.logins.get() == 0, "the password hash went to the other board: logins=" + d.logins.get());
        }
    }

    private static void sameOrNoSerialLogsIn() throws Exception {
        try (Device lower = new Device("simu000000000001"); Device none = new Device(null);
             SimutClientRegistry registry = new SimutClientRegistry()) {
            check(registry.register("SIMU000000000001", lower.config()).login(), "the same serial in lower case must log in");
            check(registry.register("SIMU000000000002", none.config()).login(), "a board that announces no serial logs in as before");
            try (SimutClient alone = new SimutClient(lower.config())) {
                check(alone.login(), "a client outside a registry expects no serial");
            }
        }
    }

    private static void redirectsRefused() throws Exception {
        SimutConfig config = SimutConfig.http("127.0.0.1", 9, "servidor", "servidor1234");
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            for (HttpClient.Redirect policy : new HttpClient.Redirect[] {HttpClient.Redirect.NORMAL, HttpClient.Redirect.ALWAYS}) {
                HttpClient following = HttpClient.newBuilder().followRedirects(policy).build();
                expectRefused(() -> new SimutClient(config, following), "SimutClient with " + policy);
                expectRefused(() -> new SimutClientRegistry(executor, following), "SimutClientRegistry with " + policy);
                expectRefused(() -> new SimutClientRegistry(executor, following, Duration.ofSeconds(5)),
                    "SimutClientRegistry with a cooldown and " + policy);
            }
            HttpClient never = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build();
            new SimutClient(config, never).close();
            new SimutClientRegistry(executor, never).close();
        } finally {
            executor.shutdownNow();
        }
    }

    private static void expectRefused(Runnable construct, String what) {
        try {
            construct.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError(what + " was accepted: a redirect would carry the password hash to another host");
    }

    private static void removeClosesClient() throws Exception {
        try (Device d = new Device("SIMU000000000001"); SimutClientRegistry registry = new SimutClientRegistry()) {
            d.release.countDown();
            SimutClient client = registry.register("SIMU000000000001", d.config());
            check(client.login(), "login before remove");
            registry.remove("SIMU000000000001");
            check(d.logouts.get() == 1, "remove(uid) must close and log out the client, logouts=" + d.logouts.get());
            boolean closed = false;
            try {
                client.login();
            } catch (SimutException e) {
                closed = e.getMessage().contains("closed");
            }
            check(closed, "removed client must be closed");
        }
    }

    private static void registerClosesReplacedClient() throws Exception {
        try (Device d = new Device("SIMU000000000001"); SimutClientRegistry registry = new SimutClientRegistry()) {
            d.release.countDown();
            SimutClient first = registry.register("SIMU000000000001", d.config());
            check(first.login(), "first client login");
            SimutClient second = registry.register("SIMU000000000001", d.config());
            check(first != second, "register must return a new client");
            check(d.logouts.get() == 1, "register(uid) must close and log out the replaced client, logouts=" + d.logouts.get());
            boolean closed = false;
            try {
                first.login();
            } catch (SimutException e) {
                closed = e.getMessage().contains("closed");
            }
            check(closed, "replaced client must be closed");
        }
    }

    private static void closeShutsDownOwnedExecutor() {
        SimutClientRegistry registry = new SimutClientRegistry();
        check(!registry.isExecutorShutdown(), "owned executor must be active before close()");
        registry.close();
        check(registry.isExecutorShutdown(), "close() must shut down the executor created by the registry");
    }
}
