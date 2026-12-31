package io.github.angelointj.simut;

import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.SensorDetail;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.TerminalSnapshot;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.ObjectInputStream;
import java.io.ObjectOutputStream;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Pure unit tests and deterministic contractual fuzzing for {@link SimutJson},
 * {@link SimutPermissions}, {@link PinPolicy}, and {@link SimutClient#sha256Latin1Hex(String)}.
 */
public final class SimutUnitAndFuzzTest {

    public static void main(String[] args) throws Exception {
        testJsonRoundTripAndNonFiniteRejection();
        testJsonDeterministicFuzz();
        testJsonStrictEdgeCases();
        testJsonRejectsRawControlCharactersInStrings();
        testAlarmLimitTokensFitTheFirmwareReader();
        testSecretMaskingInToString();
        testSimutConfigUriValidation();
        testPasswordValidation();
        testTimeoutMessagesNameTheEffectiveDuration();
        testMalformedResponseHelpers();
        testPermissions();
        testTerminalPreview();
        testPinPolicy();
        testSha256Latin1VectorAndRejection();
        testRegistrySharedAndCustomHttpClient();
        testOwnedHttpClientsCloseWithTheirOwner();
        testClosedRegistryRefusesRegister();
        testRejectedExceptionSurvivesJavaSerialization();
        testRegistryUnknownUidAndCooldownValidation();
        testSensorDetailAndDeviceStatusCompat();
        System.out.println("ALL JAVA UNIT & FUZZ TESTS PASSED.");
    }

    private static void testJsonRoundTripAndNonFiniteRejection() {
        Map<String, Object> src = Map.of(
            "name", "Câmara São João çãõ",
            "count", 42L,
            "ok", true,
            "items", List.of(1L, 2.5d, "x\"y\\z\n")
        );
        String json = SimutJson.stringify(src);
        assertTrue(json.contains("Câmara São João çãõ"), "UTF-8 must not be escaped");
        assertTrue(!json.contains("\\u"), "Must not emit &#92;uXXXX");

        Map<String, Object> parsed = SimutJson.parseObject(json);
        assertTrue("Câmara São João çãõ".equals(parsed.get("name")), "Round-trip string mismatch");
        assertTrue(Long.valueOf(42L).equals(parsed.get("count")), "Round-trip long mismatch");
        assertTrue(Boolean.TRUE.equals(parsed.get("ok")), "Round-trip boolean mismatch");

        for (double bad : new double[] {Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY}) {
            boolean threw = false;
            try {
                SimutJson.stringify(Map.of("v", bad));
            } catch (IllegalArgumentException ex) {
                threw = true;
            }
            assertTrue(threw, "Non-finite double must throw IllegalArgumentException: " + bad);
        }
    }

    private static void testJsonDeterministicFuzz() {
        String[] malformed = {
            "", "   ", "{", "}", "[", "]", "\"unterminated", "\"bad\\x\"", "\"bad\\u12\"",
            "{\"a\":}", "{\"a\":1,}", "[1,2,]", "{\"a\":1e999999999999999999999999999999999999}",
            "{\"a\":99999999999999999999999999999999}", "true trailing", "nul", "fals"
        };
        for (String input : malformed) {
            boolean threwSimut = false;
            try {
                SimutJson.parse(input);
            } catch (SimutException ex) {
                threwSimut = true;
            }
            assertTrue(threwSimut, "Malformed JSON must throw SimutException: " + input);
        }

        // Deterministic PRNG mutations (250 cases) must never crash with unchecked index/NPE errors
        Random rng = new Random(20261208L);
        String alphabet = "{}[]:,\"\\truefalsenull0123456789.-eE \t\n";
        for (int i = 0; i < 250; i++) {
            int len = 1 + rng.nextInt(48);
            StringBuilder sb = new StringBuilder(len);
            for (int j = 0; j < len; j++) {
                sb.append(alphabet.charAt(rng.nextInt(alphabet.length())));
            }
            try {
                SimutJson.parse(sb.toString());
            } catch (SimutException expected) {
                // Expected contract behavior
            }
        }
    }

    private static void testTerminalPreview() {
        // The same number of characters may occupy different numbers of bytes on the wire.
        for (long length : new long[] {2, 3}) {
            var tx = new TerminalSnapshot.Telemetry(1, 0, 0, "DATA", "HTTP", true, 200, 42, length,
                "sensitive-target", "sensitive-header", "ç");
            assertTrue(tx.truncated() == (length > 2), "plen counts UTF-8 bytes");
            var snapshot = new TerminalSnapshot(TerminalSnapshot.Channel.TEL, true, null, 2, 0, List.of(tx));
            assertTrue(!snapshot.toString().contains("sensitive") && !snapshot.toString().contains("ç"),
                "Telemetry captures must not leak into logs");
        }
        assertTrue(!new TerminalSnapshot.Syslog(1, 2, "sensitive").toString().contains("sensitive"),
            "Audit lines must not leak into logs");
    }

    private static void testPermissions() {
        assertTrue(SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT == 7433, "Service account mask must be 7433");
        assertTrue(SimutPermissions.describe(0x6000).equals(List.of("DISPLAY_VIEW", "TERMINAL_VIEW")),
            "v3.3.0-pro diagnostic permissions missing");
        assertTrue(SimutPermissions.LEGACY_ALL_BITS == 8191, "previous grant ceiling");
        assertTrue(SimutPermissions.DISPLAY_VIEW == 8192 && SimutPermissions.TERMINAL_VIEW == 16384,
            "display and terminal access are independent");
        assertTrue(SimutPermissions.ALL_BITS == 32767, "ALL_BITS must be 32767");
        assertTrue(SimutPermissions.FULL_ADMIN == 65535, "FULL_ADMIN must be 65535");
        assertTrue(SimutPermissions.isSubset(SimutPermissions.PANEL_OPERATOR, 7433), "6144 must be subset of 7433");
        assertTrue(!SimutPermissions.isSubset(SimutPermissions.PANEL_OPERATOR, 265), "6144 must NOT be subset of 265");
        assertTrue(SimutPermissions.describe(SimutPermissions.FULL_ADMIN).equals(List.of("FULL_ADMIN")),
            "FULL_ADMIN describe mismatch");
    }

    private static void testPinPolicy() {
        PinPolicy digits = new PinPolicy(4, 8, 3, 0);
        assertTrue(digits.isValidPin("1234"), "4 digits valid");
        assertTrue(digits.isValidPin("12345678"), "8 digits (maxLen) valid");
        assertTrue(!digits.isValidPin("123456789"), "9 digits (above maxLen) invalid");
        assertTrue(!digits.isValidPin("123"), "3 digits invalid");
        assertTrue(!digits.isValidPin("12AB"), "Letters invalid when alphabet=0");

        PinPolicy alnum = new PinPolicy(6, 12, 2, 1);
        assertTrue("ABC123".equals(alnum.normalizePin(" abc123 ")), "normalizePin must trim and uppercase");
        assertTrue(alnum.isValidPin("ABC123"), "6 alnum chars valid");
        assertTrue(alnum.isValidPin("ABC123456789"), "12 alnum chars (maxLen) valid");
        assertTrue(!alnum.isValidPin("ABC1234567890"), "13 alnum chars (above maxLen) invalid");
        assertTrue(!alnum.isValidPin("abc123"), "Lowercase must fail isValidPin");
    }

    private static void testSha256Latin1VectorAndRejection() {
        // Worked out outside the SDK: printf '%s' 'senhã123' | iconv -f UTF-8 -t ISO-8859-1 | sha256sum
        String got = SimutClient.sha256Latin1Hex("senhã123");
        String expected = "ff02550c60ae0b9c5282a69e85a65078c1b88fffeac9f53c241960c2f96f74f5";
        assertTrue(expected.equals(got), "Latin-1 SHA-256 vector mismatch: " + got);

        boolean rejectedEuro = false;
        try {
            SimutClient.sha256Latin1Hex("abc€1234");
        } catch (IllegalArgumentException ex) {
            rejectedEuro = true;
        }
        assertTrue(rejectedEuro, "Character > U+00FF (€) must be rejected");
    }

    private static void testRejectedExceptionSurvivesJavaSerialization() throws Exception {
        // An exception is Serializable through Throwable, and a container may serialize one (a session, a log appender, a
        // remote call). CommitResult is plain data and is not Serializable: the payload is not carried. After a round trip the
        // exception keeps its status and message, the rejected fields read as an empty list and the commit result as null.
        CommitResult result = new CommitResult("ok", false, List.of(), List.of(), List.of("users.pin"), List.of());
        SimutException.SimutRejectedException original =
            new SimutException.SimutRejectedException("Rejected: [users.pin]", List.of("users.pin"), result);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (ObjectOutputStream out = new ObjectOutputStream(bytes)) {
            out.writeObject(original);
        }
        SimutException.SimutRejectedException copy;
        try (ObjectInputStream in = new ObjectInputStream(new ByteArrayInputStream(bytes.toByteArray()))) {
            copy = (SimutException.SimutRejectedException) in.readObject();
        }
        assertTrue(copy.getStatusCode() == 200 && original.getMessage().equals(copy.getMessage()),
            "status and message must survive serialization");
        assertTrue(copy.getRejectedFields().isEmpty() && copy.getCommitResult() == null,
            "the payload is not carried: empty list and null, got " + copy.getRejectedFields() + " / " + copy.getCommitResult());
        assertTrue(original.getRejectedFields().equals(List.of("users.pin")) && original.getCommitResult() == result,
            "the original keeps its payload");
    }

    private static void testRegistrySharedAndCustomHttpClient() {
        SimutConfig cfg1 = SimutConfig.http("127.0.0.1", 18081, "server", "Server1234");
        SimutConfig cfg2 = SimutConfig.http("127.0.0.1", 18082, "server", "Server1234");

        try (SimutClientRegistry reg = new SimutClientRegistry()) {
            SimutClient c1 = reg.register("UID-1", cfg1);
            SimutClient c2 = reg.register("UID-2", cfg2);
            assertTrue(c1.httpClient() == c2.httpClient(), "Registry must share one HttpClient across devices");
            assertTrue(c1.httpClient() == reg.getHttpClient(), "Client must use registry.getHttpClient()");
        }

        HttpClient customHttp = HttpClient.newHttpClient();
        ExecutorService inlineExec = Executors.newSingleThreadExecutor();
        try (SimutClientRegistry customReg = new SimutClientRegistry(inlineExec, customHttp);
             SimutClient directClient = new SimutClient(cfg1, customHttp)) {
            SimutClient registered = customReg.register("UID-3", cfg1);
            assertTrue(registered.httpClient() == customHttp, "Registry must use custom HttpClient");
            assertTrue(directClient.httpClient() == customHttp, "Direct SimutClient must use custom HttpClient");
        } finally {
            inlineExec.shutdown();
        }
    }

    /**
     * Java 21 made {@link HttpClient} closeable; until it is closed or garbage collected its selector thread keeps
     * running. In Tomcat it outlived the undeploy (2026-12-09, Tomcat 11.0.30, seen in a thread dump). A registry or a
     * client closes the {@code HttpClient} it created, never one it was
     * given: that one belongs to the caller.
     */
    private static void testOwnedHttpClientsCloseWithTheirOwner() throws Exception {
        if (Runtime.version().feature() < 21) {
            System.out.println("  owned HttpClient close: skipped on Java " + Runtime.version().feature()
                + " (HttpClient has no close() before 21)");
            return;
        }
        SimutConfig cfg = SimutConfig.http("127.0.0.1", 18081, "server", "Server1234");

        Set<Thread> before = selectorThreads();
        SimutClientRegistry registry = new SimutClientRegistry();
        Set<Thread> registryThreads = newSelectorThreads(before);
        assertTrue(registryThreads.size() == 1, "The registry must start one HttpClient: " + registryThreads);
        registry.close();
        assertTrue(allEnded(registryThreads), "registry.close() must close the HttpClient the registry created");

        // The constructor of the MANUAL and of the Tomcat example: the HttpClient is the registry's, the executor the
        // caller's. close() ends the first and leaves the second running.
        before = selectorThreads();
        ExecutorService callerExecutor = Executors.newSingleThreadExecutor();
        try {
            SimutClientRegistry withExecutor = new SimutClientRegistry(callerExecutor);
            Set<Thread> withExecutorThreads = newSelectorThreads(before);
            assertTrue(withExecutorThreads.size() == 1, "The registry must start one HttpClient: " + withExecutorThreads);
            withExecutor.close();
            assertTrue(allEnded(withExecutorThreads),
                "registry.close() must close the HttpClient it created when the executor is the caller's");
            assertTrue(!callerExecutor.isShutdown(), "registry.close() must leave an executor it was given running");
        } finally {
            callerExecutor.shutdown();
        }

        before = selectorThreads();
        SimutClient client = new SimutClient(cfg);
        Set<Thread> clientThreads = newSelectorThreads(before);
        assertTrue(clientThreads.size() == 1, "The client must start one HttpClient: " + clientThreads);
        client.close();
        assertTrue(allEnded(clientThreads), "SimutClient.close() must close the HttpClient the client created");

        before = selectorThreads();
        HttpClient given = HttpClient.newHttpClient();
        Set<Thread> givenThreads = newSelectorThreads(before);
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            new SimutClientRegistry(executor, given).close();
            new SimutClient(cfg, given).close();
        } finally {
            executor.shutdown();
        }
        assertTrue(givenThreads.size() == 1 && givenThreads.stream().allMatch(Thread::isAlive),
            "Closing a registry or a client must leave the HttpClient it was given open");
        ((AutoCloseable) given).close();
        assertTrue(allEnded(givenThreads), "Control: closing an HttpClient must end its selector thread");
    }

    /** A closed registry may have closed its HttpClient: a client registered afterwards could never work. */
    private static void testClosedRegistryRefusesRegister() {
        SimutConfig cfg = SimutConfig.http("127.0.0.1", 18081, "server", "Server1234");
        HttpClient given = HttpClient.newHttpClient();
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            for (SimutClientRegistry registry : List.of(new SimutClientRegistry(), new SimutClientRegistry(executor, given))) {
                registry.close();
                boolean refused = false;
                try {
                    registry.register("UID-AFTER-CLOSE", cfg);
                } catch (IllegalStateException expected) {
                    refused = expected.getMessage().contains("closed");
                }
                assertTrue(refused, "register() after close() must throw IllegalStateException naming the closed registry");
                boolean leftNone = false;
                try {
                    registry.get("UID-AFTER-CLOSE");
                } catch (SimutException expected) {
                    leftNone = true;
                }
                assertTrue(leftNone, "a refused register() must leave no client behind");
            }
        } finally {
            executor.shutdown();
        }
    }

    private static Set<Thread> selectorThreads() {
        Set<Thread> found = new HashSet<>();
        for (Thread t : Thread.getAllStackTraces().keySet()) {
            if (t.getName().startsWith("HttpClient-") && t.getName().endsWith("-SelectorManager")) {
                found.add(t);
            }
        }
        return found;
    }

    private static Set<Thread> newSelectorThreads(Set<Thread> before) {
        Set<Thread> now = selectorThreads();
        now.removeAll(before);
        return now;
    }

    /** Waits for each thread to end (join returns as soon as it does), up to 5 s each. */
    private static boolean allEnded(Set<Thread> threads) throws InterruptedException {
        for (Thread t : threads) {
            t.join(5_000);
        }
        return threads.stream().noneMatch(Thread::isAlive);
    }

    private static void testJsonStrictEdgeCases() {
        String[] badInputs = {
            "\"\\uzzzz\"",
            "\"\\u+041\"",
            "[".repeat(200) + "]".repeat(200),
            "[".repeat(65) + "]".repeat(65),
            "0123",
            "-01",
            "1.",
            "1e",
            "1e+",
            ".5",
            "1\u0662"
        };
        for (String input : badInputs) {
            boolean threwSimut = false;
            try {
                SimutJson.parse(input);
            } catch (SimutException ex) {
                threwSimut = !("0123".equals(input) || "-01".equals(input)) || ex.getMessage().contains("Leading zeros");
            }
            assertTrue(threwSimut, "Strict JSON parser must reject with SimutException: " + input);
        }

        // Depth 64 must parse cleanly
        Object ok64 = SimutJson.parse("[".repeat(64) + "]".repeat(64));
        assertTrue(ok64 instanceof List<?>, "Depth 64 nesting should parse");

        // Valid RFC 8259 numbers
        assertTrue(Long.valueOf(0L).equals(SimutJson.parse("0")), "0 should parse");
        assertTrue(Long.valueOf(0L).equals(SimutJson.parse("-0")), "-0 should parse");
        assertTrue(Double.valueOf(0.5d).equals(SimutJson.parse("0.5")), "0.5 should parse");
        assertTrue(Double.valueOf(-12.34e5d).equals(SimutJson.parse("-12.34e+5")), "-12.34e+5 should parse");
    }

    private static void testJsonRejectsRawControlCharactersInStrings() {
        // RFC 8259 section 7: U+0000..U+001F must be escaped inside a string. The parser used to take them raw.
        for (int c = 0; c < 0x20; c++) {
            for (String shape : new String[] {"{\"k\":\"a%cb\"}", "{\"a%cb\":1}", "[\"%c\"]"}) {
                boolean threw = false;
                try {
                    SimutJson.parse(String.format(shape, (char) c));
                } catch (SimutException ex) {
                    threw = true;
                }
                assertTrue(threw, "a raw control character U+" + Integer.toHexString(c) + " in " + shape + " must be refused");
            }
        }
        // escaped controls, DEL, C1 and non-ASCII stay valid; whitespace between tokens is not inside a string
        assertTrue("a\tb\u0001".equals(SimutJson.parseObject("{\"k\":\"a\\tb\\u0001\"}").get("k")), "escaped controls must parse");
        assertTrue("\u007F\u0085é".equals(SimutJson.parseObject("{\"k\":\"\u007F\u0085é\"}").get("k")),
            "DEL, C1 controls and non-ASCII text are not controls in RFC 8259");
        assertTrue(Long.valueOf(1L).equals(SimutJson.parseObject("{\n\t\"a\" :\r\n 1 }").get("a")), "whitespace outside strings is fine");
        // what stringify writes parses back: a control character goes out escaped, never raw
        String out = SimutJson.stringify(Map.of("k", "a\u0001\n"));
        assertTrue(out.contains("\\u0001") && out.contains("\\n") && "a\u0001\n".equals(SimutJson.parseObject(out).get("k")),
            "a control character must be written escaped and parse back: " + out);
    }

    private static void testAlarmLimitTokensFitTheFirmwareReader() {
        // The oracle is the firmware's reader, not the SDK's: parseFloatStrict() (SystemDefs_Validate.h) takes a sign, then
        // digits and at most one dot, 1 to 15 digits in all, and the device keeps (float) strtod(token). Every finite limit
        // below 1e14 must go out as such a token; from 1e-6 up the device must keep exactly (float) value, the float it would
        // keep could it read Double.toString; below that the float when it fits, else a token within 5e-15.
        Pattern grammar = Pattern.compile("[+-]?[0-9]*\\.?[0-9]*");
        Random rnd = new Random(20261209L);
        int exact = 0;
        int rewritten = 0;
        for (int i = 0; i < 200_000; i++) {
            double v = switch (i % 4) {
                case 0 -> (rnd.nextDouble() * 2 - 1) * Math.pow(10, rnd.nextInt(22) - 8);
                case 1 -> Math.round(rnd.nextDouble() * 200_000 - 100_000) / 100.0 + Math.round(rnd.nextDouble() * 100) / 10.0;
                case 2 -> rnd.nextInt(2001) / 7.0 - 100;
                default -> Double.longBitsToDouble(rnd.nextLong());
            };
            if (!Double.isFinite(v) || Math.abs(v) >= 1e14) {
                continue;
            }
            String json = SimutJson.stringify(List.of(SimutClient.limitOnTheWire(v)));
            String token = json.substring(1, json.length() - 1);
            long digits = token.chars().filter(c -> c >= '0' && c <= '9').count();
            assertTrue(grammar.matcher(token).matches() && digits >= 1 && digits <= 15,
                "limit " + v + " went out as " + token + ", which parseFloatStrict refuses");
            if (!token.equals(Double.toString(v))) {
                rewritten++;
            }
            double read = Double.parseDouble(token);
            if (Math.abs((float) v) >= 1e-6f) {
                assertTrue((float) read == (float) v, "limit " + v + " went out as " + token + ": the device keeps "
                    + (float) read + " instead of " + (float) v);
                exact++;
            } else {
                // Here the float may need more than 15 digits: kept when it fits, else rounded to 14 decimal places
                assertTrue((float) read == (float) v || Math.abs(read - v) <= 5e-15,
                    "limit " + v + " went out as " + token + ", off by " + Math.abs(read - v));
            }
        }
        // Both branches ran, and the rewrite did: Double.toString alone fails this test (0.1 + 0.2 and the 1e-4 range).
        assertTrue(exact > 100_000 && rewritten > 10_000, "coverage: exact=" + exact + " rewritten=" + rewritten);
    }

    private static void testSecretMaskingInToString() {
        String cfgStr = SimutConfig.http("10.0.0.5", "server", "S3cr3t-Pass").toString();
        assertTrue(!cfgStr.contains("S3cr3t-Pass"), "SimutConfig.toString must not leak password");
        assertTrue(cfgStr.contains("password=***"), "SimutConfig.toString must mask password");

        String userStr = new CreatedUser("op", "TEMP9988", false).toString();
        assertTrue(!userStr.contains("TEMP9988"), "CreatedUser.toString must not leak temporaryPassword");

        String credStr = new CommitResult.IssuedCredential("op", "TEMP9988").toString();
        assertTrue(!credStr.contains("TEMP9988"), "IssuedCredential.toString must not leak password");
    }

    private static void testSimutConfigUriValidation() {
        assertTrue("http://[::1]:8080".equals(SimutConfig.http("::1", 8080, "u", "p").baseUri().toString()),
            "Bare IPv6 host should be bracketed");
        assertTrue("http://[::1]:8080".equals(SimutConfig.http("[::1]", 8080, "u", "p").baseUri().toString()),
            "Bracketed IPv6 host should remain valid");

        String[] badHosts = {"evil.com/foo", "user@host", "host?q=1", "   "};
        for (String h : badHosts) {
            boolean threw = false;
            try {
                SimutConfig.http(h, 80, "u", "p");
            } catch (IllegalArgumentException ex) {
                threw = true;
            }
            assertTrue(threw, "Invalid host must throw IllegalArgumentException: " + h);
        }

        for (int port : new int[] {0, 70000}) {
            boolean threw = false;
            try {
                SimutConfig.http("127.0.0.1", port, "u", "p");
            } catch (IllegalArgumentException ex) {
                threw = true;
            }
            assertTrue(threw, "Bad port must throw IllegalArgumentException: " + port);
        }

        URI[] badUris = {
            URI.create("ftp://127.0.0.1"),
            URI.create("http://a:b@127.0.0.1"),
            URI.create("http://127.0.0.1/sub")
        };
        for (URI u : badUris) {
            boolean threw = false;
            try {
                new SimutConfig(u, "u", "p", null, 0, null, null);
            } catch (IllegalArgumentException ex) {
                threw = true;
            }
            assertTrue(threw, "Invalid baseUri must throw IllegalArgumentException: " + u);
        }
    }

    private static void testPasswordValidation() throws Exception {
        // C0 (\n), DEL and C1 (U+0085) controls, a character above U+00FF, and the firmware floor (8, letter, digit)
        String[] alwaysBad = {"a", "Abcdef1", "12345678", "abcdefgh", "ab\ncd1234", "abc\u007F1234", "ab\u0085cd1234", "abc€1234"};
        for (String pw : alwaysBad) {
            boolean threw = false;
            try {
                SimutClient.validateNewPassword(pw);
            } catch (IllegalArgumentException ex) {
                threw = true;
            }
            assertTrue(threw, "Weak/invalid password must be rejected: " + pw.replace("\n", "\\n"));
        }
        SimutClient.validateNewPassword("Abcdef12");
        SimutClient.validateNewPassword("senhã123");
        SimutClient.validateNewPassword("NovaSenha42");

        // Sixty-four is the length of a SHA-256 in hex, which the device reads as the digest itself: 64 characters (the
        // login page sends that field as it is) and 64 bytes in UTF-8 (firmware v3.1.0-pro takes such a current password
        // of /api/login_chpass over HTTPS as the digest) are refused; one less or one more is not.
        String[] digestLength = {"a".repeat(63) + "1", "a".repeat(61) + "é" + "1", "a".repeat(62) + "é" + "1"};
        for (String pw : digestLength) {
            boolean threw = false;
            try {
                SimutClient.validateNewPassword(pw);
            } catch (IllegalArgumentException ex) {
                threw = ex.getMessage().contains("64");
            }
            assertTrue(threw, "A password of 64 characters or 64 UTF-8 bytes must be refused: " + pw.length() + " chars, "
                + pw.getBytes(java.nio.charset.StandardCharsets.UTF_8).length + " bytes");
        }
        SimutClient.validateNewPassword("a".repeat(62) + "1");
        SimutClient.validateNewPassword("a".repeat(64) + "1");
        SimutClient.validateNewPassword("a".repeat(60) + "é" + "1");

        // Over HTTPS a Latin-1 password is valid too: the firmware's StorageManager::sha256Hex decodes the UTF-8 it
        // receives back to Latin-1 before hashing. Checked through the public API: with nothing listening, a password
        // that passes validation fails later, at the network (SimutException), never with IllegalArgumentException.
        int closedPort;
        try (ServerSocket s = new ServerSocket(0)) {
            closedPort = s.getLocalPort();
        }
        SimutConfig https = new SimutConfig(URI.create("https://127.0.0.1:" + closedPort), "server", "OldPass123",
            Duration.ofMillis(500), 0, null, null);
        try (SimutClient client = new SimutClient(https)) {
            boolean reachedNetwork = false;
            try {
                client.changePassword("server", "OldPass123", "senhã123");
            } catch (IllegalArgumentException ex) {
                throw new AssertionError("Latin-1 password must pass validation over HTTPS: " + ex.getMessage(), ex);
            } catch (SimutException ex) {
                reachedNetwork = true;
            }
            assertTrue(reachedNetwork, "changePassword against a closed port must fail with SimutException");
        }
    }

    private static void testTimeoutMessagesNameTheEffectiveDuration() throws Exception {
        // waitForOnline(null) falls back to config.rebootTimeout(); the message used to print the argument ("null").
        int closedPort;
        try (ServerSocket s = new ServerSocket(0)) {
            closedPort = s.getLocalPort();
        }
        SimutConfig cfg = new SimutConfig(URI.create("http://127.0.0.1:" + closedPort), "u", "p",
            Duration.ofMillis(200), 0, Duration.ofMillis(50), Duration.ofMillis(300));
        try (SimutClient client = new SimutClient(cfg)) {
            String msg = null;
            try {
                client.waitForOnline(null);
            } catch (SimutException ex) {
                msg = ex.getMessage();
            }
            assertTrue(msg != null && msg.contains("PT0.3S") && !msg.contains("null"),
                "waitForOnline(null) timeout must name the effective duration: " + msg);
        }
    }

    private static void testMalformedResponseHelpers() {
        assertTrue(SimutClient.asMap(null).isEmpty(), "asMap(null) must be empty");
        boolean mapThrew = false;
        try {
            SimutClient.asMap("oops");
        } catch (SimutException ex) {
            mapThrew = true;
        }
        assertTrue(mapThrew, "asMap(\"oops\") must throw SimutException");

        assertTrue(SimutClient.asList(null).isEmpty(), "asList(null) must be empty");
        boolean listThrew = false;
        try {
            SimutClient.asList(123);
        } catch (SimutException ex) {
            listThrew = true;
        }
        assertTrue(listThrew, "asList(123) must throw SimutException");
    }

    private static void testRegistryUnknownUidAndCooldownValidation() throws Exception {
        try (SimutClientRegistry reg = new SimutClientRegistry()) {
            CompletableFuture<Boolean> fut = reg.syncIfConfigChangedAsync("UNKNOWN", "AAAA1111", "BBBB2222", s -> {});
            boolean failedWithSimut = false;
            try {
                fut.get();
            } catch (ExecutionException ex) {
                failedWithSimut = ex.getCause() instanceof SimutException;
            }
            assertTrue(failedWithSimut, "Unknown UID must return failed CompletableFuture with SimutException");

            boolean negThrew = false;
            try {
                reg.setSyncCooldown(Duration.ofSeconds(-1));
            } catch (IllegalArgumentException ex) {
                negThrew = true;
            }
            assertTrue(negThrew, "Negative syncCooldown must throw IllegalArgumentException");
        }
    }

    private static void testSensorDetailAndDeviceStatusCompat() {
        DeviceStatus legacy = new DeviceStatus("UID1", "n", "3.2.4-pro", "release", "0A1B2C3D", "127.0.0.1", 10L, 0, true, List.of());
        assertTrue(legacy.mcuTempC() == null, "10-arg DeviceStatus constructor must default mcuTempC to null");
        DeviceStatus current = new DeviceStatus("UID1", "n", "3.2.6-pro", "release", "0A1B2C3D", "127.0.0.1", 10L, 0, true, List.of(), 34.5);
        assertTrue(Double.valueOf(34.5).equals(current.mcuTempC()), "11-arg DeviceStatus must preserve mcuTempC");

        List<SensorDetail.PinAssignment> pins = new java.util.ArrayList<>(List.of(new SensorDetail.PinAssignment("1-Wire", 0)));
        List<SensorDetail.CalibrationPoint> pts = new java.util.ArrayList<>(List.of(new SensorDetail.CalibrationPoint(20.0, 20.5)));
        List<SensorDetail.ChannelDetail> channels = new java.util.ArrayList<>(List.of(
            new SensorDetail.ChannelDetail("temp", "ch_temp", "°C", 2, 4.25, 4.25, 2.0, 8.0, 0.0, "lin", pts)));
        SensorDetail detail = new SensorDetail(0, "Câmara 1", "STM0001", "DS18B20", "", 0L, 12, "", pins,
            false, false, 10L, 0, 10, 10, 10, 2000L, 2000L, 1, 100L, true, channels);
        var reading = new DeviceStatus.LiveReading(0, 0, "STM0001", "Câmara 1", "DS18B20", 4.25, null, null);
        assertTrue(!reading.calibrationBlocked() && !detail.calibrationBlocked(),
            "Legacy constructors must not report a calibration block");
        pins.clear();
        pts.clear();
        channels.clear();
        assertTrue(detail.pins().size() == 1 && detail.channels().size() == 1 && detail.channels().get(0).points().size() == 1,
            "SensorDetail must defensively copy lists");

        try (SimutClient client = new SimutClient(SimutConfig.http("127.0.0.1", 1, "u", "p"))) {
            for (int bad : new int[] {-1, 16}) {
                boolean threw = false;
                try {
                    client.getSensorDetail(bad);
                } catch (IllegalArgumentException ex) {
                    threw = true;
                }
                assertTrue(threw, "getSensorDetail(" + bad + ") must throw IllegalArgumentException before any HTTP call");
            }
        }
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
