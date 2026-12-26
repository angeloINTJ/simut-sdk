package io.github.angelointj.simut;

import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Hardware bench check of how the firmware reads an alarm limit, and of the SDK fix that writes one in that form. The
 * firmware takes a limit only as a plain decimal of at most 15 digits ({@code parseFloatStrict},
 * {@code PARSE_FLOAT_EXACT_DIGITS}); {@code Double.toString}, which the SDK used before, writes {@code 0.1 + 0.2} with
 * 17 digits and {@code 0.0005} with an exponent.
 *
 * <p>Environment: SIMUT_BENCH_URL and SIMUT_BENCH_ADMIN_PASS. With SIMUT_BENCH_ADMIN_OTP (the temporary password that
 * {@code system admin reset confirm} prints on the serial console) it first completes the forced change of the admin
 * password to SIMUT_BENCH_ADMIN_PASS. Never prints secrets.
 *
 * <p>What it changes on the board: the alarm limits, the alarm switch and the maintenance window of the first active
 * sensor. That sensor's alarms stay off for the whole run, so no limit set here can trip one (the firmware skips a
 * slot whose alarms are off, {@code AppManager_HistoryAlarm.cpp}), and the three go back to what they were in a
 * {@code finally}. Restore the flash backup after a bench session.
 *
 * <p>Every check runs even when one before it failed; the run ends with the list of failed checks and exit code 1.
 * Against the simulator they fail by design where it differs from the board: check 5 (it compares min and max as
 * {@code double}), 8 (it reads 167772.15 back, not the float's 167772.16) and 9 (its JSON has spaces and every digit).
 */
public final class SimutBenchAlarmLimitTest {
    private static final Duration REQ = Duration.ofSeconds(15);
    private static final String NOT_A_NUMBER = "Alarm limit is not a number";
    private static final String OUT_OF_RANGE = "Alarm limit outside channel range";
    private static final List<String> FAILED = new ArrayList<>();

    private interface Check {
        void run() throws Exception;
    }

    private record Token(String text, double value) {
    }

    private record Range(String key, double lo, double hi, double below, double above, double mid) {
    }

    public static void main(String[] args) throws Exception {
        URI base = URI.create(requireEnv("SIMUT_BENCH_URL"));
        String adminPass = requireEnv("SIMUT_BENCH_ADMIN_PASS");
        String otp = System.getenv("SIMUT_BENCH_ADMIN_OTP");
        if (otp != null && !otp.isEmpty()) {
            completeForcedChange(base, otp, adminPass);
        }
        SimutConfig cfg = new SimutConfig(base, "admin", adminPass, REQ, 4, Duration.ofSeconds(2), Duration.ofSeconds(60));
        HttpClient http = HttpClient.newBuilder().connectTimeout(REQ).build();
        try (SimutClient adm = new SimutClient(cfg)) {
            List<SimutSensor> sensors = adm.listSensors();
            SimutSensor orig = sensors.stream()
                .filter(s -> s.active() && !"UNKNOWN".equals(s.typeName()))
                .findFirst()
                .orElseGet(() -> sensors.stream().filter(SimutSensor::active).findFirst()
                    .orElseThrow(() -> new IllegalStateException("No active sensor slot on the board")));
            int slot = orig.slot();
            System.out.println("ALARM LIMITS: slot " + slot + " (" + orig.typeName() + "), alarms "
                + (orig.alarmsActive() ? "on" : "off") + ", maintenance " + orig.maintRemainingSec() + " s, limits "
                + orig.limits());
            try {
                CommitResult off = adm.updateAlarms(List.of(
                    AlarmLimitsUpdate.forSlot(slot).active(false).maintSeconds(0).build()));
                assertTrue(!off.reboot() && !sensor(adm, slot).alarmsActive(),
                    "The alarms of slot " + slot + " did not turn off");
                Bench b = new Bench(adm, http, base, adminPass, slot);
                check("1 the tokens the old SDK wrote are refused", b::oldSdkTokens);
                check("2 an exponent or a 16th digit is refused, as a pair and as tmin", b::refusedTokens);
                check("3 15 digits, a quoted number, 0.0005 and -15 are taken", b::acceptedTokens);
                check("4 updateAlarms writes computed limits the board takes", b::sdkComputedLimits);
                check("5 equal or swapped limits: the board rewrites the maximum", b::equalOrSwapped);
                check("6 slots[].lim with an exponent is rejected and changes nothing", b::slotsLim);
                check("7 maint with an exponent is ignored without a word", b::maintToken);
                check("8 the ranges of the four channels", b::channelRanges);
                check("9 readback: two decimals in /api/sensors, one in /api/alarms", b::readbackFormat);
            } finally {
                restore(adm, orig);
            }
        }
        if (!FAILED.isEmpty()) {
            System.out.println("ALARM LIMITS FAILED: " + FAILED);
            System.exit(1);
        }
        System.out.println("ALARM LIMITS: all 9 checks passed");
    }

    private static final class Bench {
        private final SimutClient adm;
        private final HttpClient http;
        private final URI base;
        private final String adminPass;
        private final int slot;

        Bench(SimutClient adm, HttpClient http, URI base, String adminPass, int slot) {
            this.adm = adm;
            this.http = http;
            this.base = base;
            this.adminPass = adminPass;
            this.slot = slot;
        }

        /** The alarms entry of this slot, its alarms kept off, with the given fields. */
        private String entry(String fields) {
            return "{\"alarms\":{\"sensors\":[{\"idx\":" + slot + ",\"active\":false," + fields + "}]}}";
        }

        void oldSdkTokens() {
            // What SimutJson wrote before the fix (Double.toString) for two limits a caller computes.
            String sum = Double.toString(0.1 + 0.2);
            String small = Double.toString(0.0005);
            Map<String, ChannelLimit> before = sensor(adm, slot).limits();
            refused(entry("\"temp\":[" + sum + ",30.0]"), NOT_A_NUMBER);
            refused(entry("\"hum\":[" + small + ",50.0]"), NOT_A_NUMBER);
            same(before, "A refused commit");
            System.out.println("  400 \"" + NOT_A_NUMBER + "\" for temp [" + sum + ",30.0] and hum [" + small + ",50.0]");
        }

        void refusedTokens() {
            Map<String, ChannelLimit> before = sensor(adm, slot).limits();
            String[] tokens = {"21.11111111111111", "0.30000000000000004", "5.0E-4", "5e-4", "-1.5E1", "1234567890123456"};
            for (String t : tokens) {
                refused(entry("\"temp\":[" + t + ",30.0]"), NOT_A_NUMBER);
                refused(entry("\"tmin\":" + t), NOT_A_NUMBER);
            }
            same(before, "A refused commit");
            System.out.println("  400 for " + String.join(" ", tokens) + ", each as temp [t,30.0] and as tmin");
        }

        void acceptedTokens() {
            Token[] tokens = {
                new Token("21.1111111111111", 21.1111111111111),
                new Token("\"21.1111111111111\"", 21.1111111111111),
                new Token("0.0005", 0.0005),
                new Token("-15", -15.0),
            };
            List<String> seen = new ArrayList<>();
            for (Token t : tokens) {
                taken(entry("\"temp\":[" + t.text() + ",30.0]"));
                seen.add(t.text() + " -> " + limit("temp", t.value(), 30.0));
            }
            System.out.println("  200, read back as the float: " + seen);
        }

        void sdkComputedLimits() {
            double tMin = 0.1 + 0.2;
            double tMax = 190.0 / 9;
            double hMin = 0.0005;
            double hMax = 50.0;
            System.out.println("  on the wire: temp " + wire(tMin, tMax) + ", hum " + wire(hMin, hMax));
            CommitResult r = adm.updateAlarms(List.of(
                AlarmLimitsUpdate.forSlot(slot).active(false).temp(tMin, tMax).hum(hMin, hMax).build()));
            assertTrue(!r.reboot(), "updateAlarms rebooted the board");
            System.out.println("  200, read back: temp " + limit("temp", tMin, tMax) + ", hum " + limit("hum", hMin, hMax));
        }

        void equalOrSwapped() {
            taken(entry("\"temp\":[5,5.0000001]"));
            String equal = limit("temp", 5.0, 5.1);
            taken(entry("\"temp\":[30,20]"));
            String swapped = limit("temp", 30.0, 30.1);
            System.out.println("  200 with nothing in rejected: [5,5.0000001] -> " + equal + ", [30,20] -> " + swapped);
        }

        void slotsLim() {
            Map<String, ChannelLimit> before = sensor(adm, slot).limits();
            // A real commit: the firmware refuses a dry run that carries slots ("accepts sys, net and alarms only, and
            // users in a dry run"). Its apply pass starts from the stored record and writes only the keys present, so
            // an entry with nothing but a bad lim changes nothing (WebManager_Commit.cpp, slots pass 2).
            String payload = "{\"slots\":{\"s\":[{\"i\":" + slot + ",\"lim\":{\"temp\":[5.0E-4,30.0]}}]}}";
            CommitResult real = adm.commitAll(payload, false, false, false);
            assertTrue(!real.reboot() && real.applied().isEmpty() && real.rejected().equals(List.of("slots.lim")),
                "Commit: reboot " + real.reboot() + ", applied " + real.applied() + ", rejected " + real.rejected());
            same(before, "slots[].lim with an exponent");
            System.out.println("  200 with rejected [slots.lim], nothing applied, no reboot; limits unchanged");
        }

        void maintToken() {
            assertTrue(sensor(adm, slot).maintRemainingSec() == 0, "The maintenance window was open before the check");
            taken(entry("\"maint\":6.0E1"));
            int afterExponent = sensor(adm, slot).maintRemainingSec();
            assertTrue(afterExponent == 0, "maint 6.0E1 opened a window of " + afterExponent + " s");
            taken(entry("\"maint\":60"));
            int open = sensor(adm, slot).maintRemainingSec();
            assertTrue(open > 0 && open <= 60, "maint 60 left a window of " + open + " s");
            taken(entry("\"maint\":0"));
            int closed = sensor(adm, slot).maintRemainingSec();
            assertTrue(closed == 0, "maint 0 left a window of " + closed + " s");
            System.out.println("  maint 6.0E1: 200, nothing in rejected, no window; control maint 60: " + open + " s left");
        }

        void channelRanges() {
            Range[] ranges = {
                new Range("temp", -327.68, 327.66, -327.69, 327.67, 0.0),
                new Range("hum", 0.0, 102.3, -0.01, 102.4, 50.0),
                new Range("press", 0.0, 1638.3, -0.01, 1638.4, 500.0),
                new Range("lux", 0.0, 167772.15, -0.01, 167772.2, 1000.0),
            };
            List<String> seen = new ArrayList<>();
            for (Range r : ranges) {
                taken(entry(pair(r.key(), r.lo(), r.mid())));
                String low = limit(r.key(), r.lo(), r.mid());
                taken(entry(pair(r.key(), r.mid(), r.hi())));
                String high = limit(r.key(), r.mid(), r.hi());
                Map<String, ChannelLimit> before = sensor(adm, slot).limits();
                refused(entry(pair(r.key(), r.below(), r.mid())), OUT_OF_RANGE);
                refused(entry(pair(r.key(), r.mid(), r.above())), OUT_OF_RANGE);
                same(before, "A refused commit");
                seen.add(r.key() + " takes " + low + " and " + high + ", refuses " + r.below() + " and " + r.above());
            }
            System.out.println("  " + String.join("; ", seen));
        }

        void readbackFormat() throws Exception {
            taken(entry("\"temp\":[21.1111111111111,30.0],\"hum\":[0.0005,50.0]"));
            // The board keeps one session per account (allocSessionSlot reuses the slot of the same user), so this
            // login ends the SDK's; its next call logs in again.
            String token = rawLogin(http, base, "admin", adminPass);
            String sensors;
            String alarms;
            try {
                sensors = rawGet("/api/sensors", token);
                alarms = rawGet("/api/alarms", token);
            } finally {
                rawLogout(http, base, token);
            }
            String lim = fragment(sensors, "\\{\"i\":" + slot + ",[^{}]*\"lim\":(\\{[^}]*\\})");
            String legacy = fragment(alarms, "\\{\"idx\":" + slot + ",[^{}]*?(\"tmin\":[^,]*,\"tmax\":[^,]*,\"hmin\":[^,]*,\"hmax\":[^,]*),");
            System.out.println("  /api/sensors lim of slot " + slot + ": " + lim);
            System.out.println("  /api/alarms of slot " + slot + ": " + legacy);
            assertTrue(lim.startsWith("{\"temp\":[21.11,30.00],\"hum\":[0.00,50.00],"),
                "/api/sensors does not print two decimals: " + lim);
            assertTrue(legacy.equals("\"tmin\":21.1,\"tmax\":30.0,\"hmin\":0.0,\"hmax\":50.0"),
                "/api/alarms does not print one decimal: " + legacy);
        }

        private void refused(String payload, String error) {
            try {
                adm.commitAll(payload, false, false, false);
            } catch (SimutApiException e) {
                Object got = SimutJson.parseObject(e.getResponseBody()).get("error");
                assertTrue(e.getStatusCode() == 400 && error.equals(got),
                    "Expected 400 \"" + error + "\", got " + e.getStatusCode() + " " + e.getResponseBody() + " for " + payload);
                return;
            }
            throw new AssertionError("Taken, expected 400 \"" + error + "\": " + payload);
        }

        private void taken(String payload) {
            CommitResult r = adm.commitAll(payload, false, false, false);
            assertTrue(!r.reboot() && r.rejected().isEmpty(),
                "Reboot " + r.reboot() + ", rejected " + r.rejected() + " for " + payload);
        }

        /** Checks that a channel reads back as the float of each bound, to two decimals, and returns what it read. */
        private String limit(String key, double min, double max) {
            ChannelLimit got = sensor(adm, slot).limits().get(key);
            String want = "[" + floatTo(min, 2) + "," + floatTo(max, 2) + "]";
            String have = got == null || got.min() == null || got.max() == null
                ? String.valueOf(got) : "[" + to(got.min(), 2) + "," + to(got.max(), 2) + "]";
            assertTrue(want.equals(have), key + " reads back " + have + ", expected " + want + " (the float, to two decimals)");
            return have;
        }

        private void same(Map<String, ChannelLimit> before, String what) {
            Map<String, ChannelLimit> after = sensor(adm, slot).limits();
            assertTrue(before.equals(after), what + " changed the limits: " + before + " -> " + after);
        }

        private String rawGet(String path, String token) throws Exception {
            HttpResponse<String> resp = http.send(get(base, path, token), HttpResponse.BodyHandlers.ofString());
            assertTrue(resp.statusCode() == 200, "GET " + path + ": HTTP " + resp.statusCode());
            return resp.body();
        }
    }

    private static String pair(String key, double min, double max) {
        return "\"" + key + "\":[" + Double.toString(min) + "," + Double.toString(max) + "]";
    }

    /** The JSON the SDK puts on the wire for a pair of limits. */
    private static String wire(double min, double max) {
        return SimutJson.stringify(List.of(SimutClient.limitOnTheWire(min), SimutClient.limitOnTheWire(max)));
    }

    /** What C's printf("%.Nf") prints for the float the device keeps: the exact binary value, rounded half-even. */
    private static String floatTo(double v, int decimals) {
        return new BigDecimal((double) (float) v).setScale(decimals, RoundingMode.HALF_EVEN).toPlainString();
    }

    private static String to(double v, int decimals) {
        return BigDecimal.valueOf(v).setScale(decimals, RoundingMode.HALF_EVEN).toPlainString();
    }

    private static String fragment(String body, String regex) {
        Matcher m = Pattern.compile(regex).matcher(body);
        assertTrue(m.find(), "Pattern " + regex + " not found in the response");
        return m.group(1);
    }

    private static SimutSensor sensor(SimutClient adm, int slot) {
        return adm.listSensors().get(slot);
    }

    private static void check(String name, Check c) {
        try {
            c.run();
            System.out.println("ALARM LIMITS " + name + ": OK");
        } catch (Exception | AssertionError e) {
            FAILED.add(name);
            System.out.println("ALARM LIMITS " + name + ": FAILED: " + e);
        }
    }

    private static void restore(SimutClient adm, SimutSensor orig) {
        Map<String, ChannelLimit> l = orig.limits();
        AlarmLimitsUpdate.Builder b = AlarmLimitsUpdate.forSlot(orig.slot()).active(orig.alarmsActive())
            .maintSeconds(Math.min(orig.maintRemainingSec(), SimutClient.MAINT_MAX_SEC));
        if (l.get("temp") != null) {
            b.temp(l.get("temp"));
        }
        if (l.get("hum") != null) {
            b.hum(l.get("hum"));
        }
        if (l.get("press") != null) {
            b.press(l.get("press"));
        }
        ChannelLimit lux = l.get("lux");
        if (lux != null && lux.min() != null && lux.max() != null) {
            b.lux(lux.min(), lux.max());
        }
        adm.updateAlarms(List.of(b.build()));
        SimutSensor now = sensor(adm, orig.slot());
        System.out.println("ALARM LIMITS: slot " + orig.slot() + " restored: alarms " + (now.alarmsActive() ? "on" : "off")
            + ", maintenance " + now.maintRemainingSec() + " s, limits " + now.limits());
    }

    private static void completeForcedChange(URI base, String otp, String newPass) {
        SimutConfig c = new SimutConfig(base, "admin", otp, REQ, 4, Duration.ofSeconds(2), Duration.ofSeconds(60));
        try (SimutClient a = new SimutClient(c)) {
            assertTrue(!a.login(), "The admin login with the temporary password did not ask for a new password");
            a.changeForcedPassword(newPass);
        }
        System.out.println("ALARM LIMITS: admin password changed from the temporary one");
    }

    private static String rawLogin(HttpClient http, URI base, String user, String password) throws Exception {
        HttpResponse<String> init = http.send(get(base, "/api/login_init", null), HttpResponse.BodyHandlers.ofString());
        String nonce = String.valueOf(SimutJson.parseObject(init.body()).get("nonce"));
        String form = "user=" + URLEncoder.encode(user, StandardCharsets.UTF_8)
            + "&pass=" + SimutClient.sha256Latin1Hex(password) + "&nonce=" + nonce;
        HttpResponse<String> resp = http.send(HttpRequest.newBuilder(base.resolve("/api/login")).timeout(REQ)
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
