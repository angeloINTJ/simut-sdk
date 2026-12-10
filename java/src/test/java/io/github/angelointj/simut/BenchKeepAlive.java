package io.github.angelointj.simut;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Authenticator;
import java.net.CookieHandler;
import java.net.InetSocketAddress;
import java.net.ProxySelector;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicInteger;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;

/**
 * The keep-alive idle boundary of a real board, measured instead of assumed. The board drops a connection that sat
 * idle for HTTP_MAX_DATA_WAIT (5 s); a request written into it at that instant is never read, and the JDK resends by
 * itself only idempotent methods. Where exactly the drop lands is read from the board first (it was 5045..5046 ms
 * over TLS on 2026-12-09, outside a fixed 4.96..5.04 s sweep), then POSTs are spaced around it.
 *
 * <p>Each gap is tried with a plain {@link HttpClient#send} (the control: it fails when the race happens) and with
 * the SDK's public path, whose sends are counted, so a run reports how often the resend really ran. Zero SDK failures
 * with zero resends proves nothing, and the report says so instead of passing it off as coverage.
 */
final class BenchKeepAlive {
    private static final Duration REQ = Duration.ofSeconds(20);

    record Result(long idleCloseMs, int plainOk, int plainFailed, int sdkOk, int sdkFailed, int sdkResends) {
        /** Whether the race hit at least one SDK call: without that, zero SDK failures proves nothing about the resend. */
        boolean exercised() {
            return sdkResends > 0;
        }

        String describe() {
            String race = exercised()
                ? "the race hit the plain path " + plainFailed + " times and SDK calls " + sdkResends + " times"
                : "the race did not hit an SDK call in this run (plain failures: " + plainFailed
                    + "), so the resend was not exercised";
            return "idle close at " + idleCloseMs + " ms; plain " + plainOk + " ok / " + plainFailed + " failed; SDK "
                + sdkOk + " ok / " + sdkFailed + " failed, resent " + sdkResends + " times; " + race;
        }
    }

    private BenchKeepAlive() {
    }

    /**
     * Milliseconds from the end of an answer to the board closing the idle connection: the smallest of three, read on
     * a raw socket (TLS when {@code ssl} is given) so no client pool stands in between.
     */
    static long measureIdleCloseMs(URI base, SSLContext ssl) throws IOException {
        long best = Long.MAX_VALUE;
        for (int i = 0; i < 3; i++) {
            try (Socket s = open(base, ssl)) {
                OutputStream out = s.getOutputStream();
                out.write(("GET /api/login_init HTTP/1.1\r\nHost: " + base.getHost() + ":" + base.getPort()
                    + "\r\nConnection: keep-alive\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                out.flush();
                InputStream in = s.getInputStream();
                readOneAnswer(in);
                long t0 = System.nanoTime();
                try {
                    while (in.read() != -1) {
                        // the board sends nothing more; -1 is its close
                    }
                } catch (SocketTimeoutException silent) {
                    throw new IOException("The board kept an idle connection open for 30 s: is its idle drop gone?", silent);
                } catch (IOException closedHard) {
                    // a reset is a close too
                }
                best = Math.min(best, (System.nanoTime() - t0) / 1_000_000);
            }
        }
        return best;
    }

    /**
     * POSTs spaced from {@code centerMs - 14} to {@code centerMs + 4} ms after the previous answer, two per gap and
     * path. {@code plainPost} is a ready request (with its own session); {@code sdkCall} is one call of the SDK's public
     * API made through {@code counted}.
     */
    static Result sweep(HttpClient http, HttpRequest plainPost, CountingClient counted, Runnable sdkCall, long centerMs)
        throws InterruptedException {
        if (centerMs < 100) {
            throw new IllegalStateException("The board closed an idle connection after " + centerMs
                + " ms: this sweep needs keep-alive");
        }
        int[] n = new int[5];
        for (long gap = centerMs - 14; gap <= centerMs + 4; gap += 2) {
            for (int rep = 0; rep < 2; rep++) {
                plainSend(http, plainPost); // fresh answer: the idle clock of this connection starts now
                Thread.sleep(gap);
                n[plainSend(http, plainPost) ? 0 : 1]++;

                sdkCall.run(); // the same for the SDK's connection
                Thread.sleep(gap);
                int before = counted.sends.get();
                try {
                    sdkCall.run();
                    n[2]++;
                } catch (SimutException e) {
                    n[3]++;
                }
                n[4] += Math.max(0, counted.sends.get() - before - 1);
            }
        }
        return new Result(centerMs, n[0], n[1], n[2], n[3], n[4]);
    }

    /**
     * The control. Only the race's own signature counts as a failure here; any other I/O error means this run is not
     * measuring what it says, and it stops the bench instead of being counted as the race.
     */
    static boolean plainSend(HttpClient http, HttpRequest post) throws InterruptedException {
        try {
            HttpResponse<String> resp = http.send(post, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            if (resp.statusCode() != 200) {
                throw new AssertionError("Control POST answered HTTP " + resp.statusCode() + ": " + resp.body());
            }
            return true;
        } catch (IOException e) {
            if (closedUnanswered(e)) {
                return false;
            }
            throw new AssertionError("Control POST failed with an I/O error that is not the idle-close race: " + e, e);
        }
    }

    /** What the JDK reports when the board closed a reused connection before any byte of the answer. */
    static boolean closedUnanswered(IOException e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            String msg = t.getMessage();
            if (msg != null && msg.contains("header parser received no bytes")) {
                return true;
            }
        }
        return false;
    }

    private static Socket open(URI base, SSLContext ssl) throws IOException {
        Socket raw = new Socket();
        raw.connect(new InetSocketAddress(base.getHost(), base.getPort()), (int) REQ.toMillis());
        raw.setSoTimeout(30_000);
        if (ssl == null) {
            return raw;
        }
        SSLSocket s = (SSLSocket) ssl.getSocketFactory().createSocket(raw, base.getHost(), base.getPort(), true);
        SSLParameters p = s.getSSLParameters();
        p.setEndpointIdentificationAlgorithm("HTTPS");
        s.setSSLParameters(p);
        s.startHandshake();
        return s;
    }

    /** Reads the status line, the headers and Content-Length bytes of body. */
    private static void readOneAnswer(InputStream in) throws IOException {
        ByteArrayOutputStream head = new ByteArrayOutputStream();
        int b;
        while ((b = in.read()) != -1) {
            head.write(b);
            byte[] h = head.toByteArray();
            int len = h.length;
            if (len >= 4 && h[len - 4] == '\r' && h[len - 3] == '\n' && h[len - 2] == '\r' && h[len - 1] == '\n') {
                break;
            }
        }
        String headers = head.toString(StandardCharsets.ISO_8859_1);
        long length = Arrays.stream(headers.split("\r\n"))
            .filter(l -> l.toLowerCase(Locale.ROOT).startsWith("content-length:"))
            .mapToLong(l -> Long.parseLong(l.substring(l.indexOf(':') + 1).trim()))
            .findFirst()
            .orElseThrow(() -> new IOException("Answer without Content-Length: " + headers.lines().findFirst().orElse("")));
        for (long i = 0; i < length; i++) {
            if (in.read() == -1) {
                throw new IOException("Answer body cut at " + i + " of " + length + " bytes");
            }
        }
    }

    /**
     * Delegates everything to a real client and counts the sends (two for one call is one resend) and the status of
     * every answer that arrived (a send that threw has none). The SDK sends with {@code sendAsync} since 2026-12-10 (its
     * deadline covers the whole answer); this client counted only {@code send}, and the bench read "answers were []" and
     * "resent 0 times" until it counted both. The status is taken when the headers arrive, inside the body handler, so
     * it is recorded before the caller's {@code get()} returns, and the future handed back is the real one, which the
     * SDK cancels at its deadline.
     */
    static final class CountingClient extends HttpClient {
        private final HttpClient d;
        final AtomicInteger sends = new AtomicInteger();
        final List<Integer> statuses = Collections.synchronizedList(new ArrayList<>());

        CountingClient(HttpClient delegate) {
            this.d = delegate;
        }

        @Override
        public Optional<CookieHandler> cookieHandler() {
            return d.cookieHandler();
        }

        @Override
        public Optional<Duration> connectTimeout() {
            return d.connectTimeout();
        }

        @Override
        public Redirect followRedirects() {
            return d.followRedirects();
        }

        @Override
        public Optional<ProxySelector> proxy() {
            return d.proxy();
        }

        @Override
        public SSLContext sslContext() {
            return d.sslContext();
        }

        @Override
        public SSLParameters sslParameters() {
            return d.sslParameters();
        }

        @Override
        public Optional<Authenticator> authenticator() {
            return d.authenticator();
        }

        @Override
        public Version version() {
            return d.version();
        }

        @Override
        public Optional<Executor> executor() {
            return d.executor();
        }

        @Override
        public <T> HttpResponse<T> send(HttpRequest req, HttpResponse.BodyHandler<T> handler)
            throws IOException, InterruptedException {
            sends.incrementAndGet();
            HttpResponse<T> resp = d.send(req, handler);
            statuses.add(resp.statusCode());
            return resp;
        }

        @Override
        public <T> CompletableFuture<HttpResponse<T>> sendAsync(HttpRequest req, HttpResponse.BodyHandler<T> handler) {
            sends.incrementAndGet();
            return d.sendAsync(req, recording(handler));
        }

        @Override
        public <T> CompletableFuture<HttpResponse<T>> sendAsync(HttpRequest req, HttpResponse.BodyHandler<T> handler,
            HttpResponse.PushPromiseHandler<T> push) {
            sends.incrementAndGet();
            return d.sendAsync(req, recording(handler), push);
        }

        private <T> HttpResponse.BodyHandler<T> recording(HttpResponse.BodyHandler<T> handler) {
            return info -> {
                statuses.add(info.statusCode());
                return handler.apply(info);
            };
        }
    }
}
