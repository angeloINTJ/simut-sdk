package com.example.simut;

import com.example.simut.DeviceRepository.AlarmEvent;
import com.example.simut.DeviceRepository.DeviceRow;
import com.example.simut.DeviceRepository.Reading;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.SimutException;
import io.github.angelointj.simut.model.DeviceSnapshot;
import jakarta.servlet.ServletContext;
import jakarta.servlet.ServletException;
import jakarta.servlet.annotation.WebServlet;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.lang.System.Logger.Level;
import java.net.InetAddress;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import java.util.regex.Pattern;

/**
 * What the device posts: telemetry on {@code /webhook/simut} and the alarm line (the "2nd line") on
 * {@code /webhook/simut/alarm}. Both carry the device's identity in {@code X-SIMUT-*} headers; the device does not
 * cryptographically sign payloads, but when {@code t_key} is configured it sends {@code Authorization: Bearer <t_key>}
 * (or a custom {@code Name: value} header if {@code t_key} contains {@code :}). When {@code SIMUT_WEBHOOK_KEY} is set,
 * this servlet verifies it in constant time alongside origin/source checks.
 *
 * <p>The device waits 4 s for the answer and sends the batch again after that (any {@code 2xx} empties its queue,
 * any other status keeps it). So the values are written to the database before the answer, and the slow part, reading
 * the device back to equalize the database, runs afterwards in the registry's virtual threads.
 *
 * <p>This is a deployment-behind-a-LAN example. Behind a reverse proxy, {@code getRemoteAddr()} is the proxy's address:
 * configure Tomcat's {@code RemoteIpValve} for the proxies you trust instead of reading {@code X-Forwarded-For} here.
 */
@WebServlet(name = "SimutWebhook", urlPatterns = {"/webhook/simut", "/webhook/simut/alarm"})
public final class SimutWebhookServlet extends HttpServlet {

    private static final long serialVersionUID = 1L;
    private static final System.Logger LOG = System.getLogger(SimutWebhookServlet.class.getName());

    /** A real batch is a few KiB; the cap only bounds what an unauthenticated caller can make us read and parse. */
    static final int MAX_BODY_BYTES = 256 * 1024;

    /** 8 uppercase hex digits from the device; lowercase is accepted because the SDK compares ignoring case. */
    private static final Pattern CFG_CRC = Pattern.compile("[0-9A-Fa-f]{8}");
    /** Telemetry keys: t temperature, u humidity, p pressure, l light, followed by the sensor's id or slot. */
    private static final String CHANNEL_PREFIXES = "tupl";
    private static final int MAX_CHANNEL_LENGTH = 80;
    /** 9999-12-31T23:59:59Z: beyond it a timestamptz insert fails with "out of range" instead of a clean 400. */
    private static final long MAX_EPOCH_SECONDS = 253_402_300_799L;
    /**
     * How far ahead of this server's clock a record may be dated. The first copy of (device, ts, channel) wins, so that a
     * resend is not stored twice: a record dated in the future, from a device whose clock ran ahead or from a forged POST,
     * would take the place of the real reading when that instant comes, and the device, answered 200, drops its copy
     * (reproduced in the 2026-12-10 review). Old records are kept: a device resends what it held during an outage.
     */
    private static final long FUTURE_TOLERANCE_SECONDS = 300;

    private transient SimutClientRegistry registry;
    private transient DeviceRepository repository;
    private transient String webhookHeaderName;
    private transient byte[] webhookHeaderValue;
    private transient boolean webhookBearer;
    private final transient RejectionLog rejections = new RejectionLog();

    /**
     * A refused webhook is logged at most once a minute per source and reason, with the count of the ones left out. Every
     * refusal used to be a WARNING line, and a machine on the LAN posting random uids wrote 27 MB of log in 8 s in the
     * 2026-12-10 review. The first refusal of a source still shows at once, with its uid: step 6 of the README relies on
     * it to find the serial of a new device. At most 1024 sources are kept; past that the memory starts over.
     */
    static final class RejectionLog {
        private static final long INTERVAL_NANOS = TimeUnit.MINUTES.toNanos(1);
        private static final int MAX_KEYS = 1024;
        private final Map<String, long[]> seen = new ConcurrentHashMap<>();

        /** The line to log now, with the count of the ones left out since the last; null to leave this one out. */
        String admit(String key, String line, long nowNanos) {
            if (seen.size() >= MAX_KEYS && !seen.containsKey(key)) {
                seen.clear();
            }
            long[] state = seen.computeIfAbsent(key, k -> new long[] {nowNanos - INTERVAL_NANOS, 0});
            synchronized (state) {
                if (nowNanos - state[0] < INTERVAL_NANOS) {
                    state[1]++;
                    return null;
                }
                long leftOut = state[1];
                state[0] = nowNanos;
                state[1] = 0;
                return leftOut == 0 ? line
                    : line + " (e mais " + leftOut + " recusa(s) igual(is) desta origem no último minuto, fora do log)";
            }
        }
    }

    /** What a batch turned into: the items to store, and how many were skipped, with the first reason. */
    private record Parsed<T>(List<T> items, int skipped, String firstProblem) {
    }

    /** One record of the batch is not what the device sends: it is skipped, with this reason in the log. */
    private static final class InvalidBody extends Exception {
        private static final long serialVersionUID = 1L;

        InvalidBody(String message) {
            super(message);
        }
    }

    @Override
    public void init() throws ServletException {
        ServletContext context = getServletContext();
        registry = (SimutClientRegistry) context.getAttribute(SimutBootstrap.ATTR_REGISTRY);
        repository = (DeviceRepository) context.getAttribute(SimutBootstrap.ATTR_REPOSITORY);
        if (registry == null || repository == null) {
            throw new ServletException("SimutBootstrap não iniciou o registry; veja o log de início da aplicação.");
        }
        String key = SimutBootstrap.env("SIMUT_WEBHOOK_KEY");
        if (key != null) {
            int colon = key.indexOf(':');
            if (colon > 0) {
                webhookHeaderName = key.substring(0, colon).strip();
                webhookHeaderValue = key.substring(colon + 1).strip().getBytes(StandardCharsets.UTF_8);
                webhookBearer = false;
            } else {
                webhookHeaderName = "Authorization";
                webhookHeaderValue = key.strip().getBytes(StandardCharsets.UTF_8);
                webhookBearer = true;
            }
        }
    }

    @Override
    protected void service(HttpServletRequest req, HttpServletResponse resp) throws IOException {
        if (!"POST".equals(req.getMethod())) {
            resp.setHeader("Allow", "POST");
            Http.error(resp, 405, "method_not_allowed", "Este endereço só recebe POST do aparelho SIMUT.");
            return;
        }
        try {
            receive(req, resp);
        } catch (SQLException e) {
            Http.sqlFailure(resp, e);
        } catch (IOException e) {
            // A body that stalls or is cut off: answered in JSON like every other refusal, never with Tomcat's own page.
            Http.ioFailure(resp, e);
        } catch (RuntimeException e) {
            Http.internalError(resp, e);
        }
    }

    private void receive(HttpServletRequest req, HttpServletResponse resp) throws IOException, SQLException {
        boolean alarmLine = req.getServletPath().endsWith("/alarm");

        // The device never sends Origin; a browser always does on a cross-site POST (form, fetch). Refusing any Origin
        // closes this door to a web page that would inject events or trigger reads of the device.
        if (req.getHeader("Origin") != null) {
            Http.error(resp, 403, "forbidden_origin", "O aparelho não envia o cabeçalho Origin; a chamada de "
                + "navegador foi recusada. Use a API em /api/devices para o painel.");
            return;
        }
        if (!Http.isJson(req.getContentType())) {
            // The device keeps what it could not deliver and sends it again, so nothing is lost while this stays.
            Http.error(resp, 415, "unsupported_media_type", "Este exemplo só recebe o modo JSON da telemetria "
                + "(Content-Type: application/json). Configure o aparelho no modo JSON; o que ele não conseguiu "
                + "enviar fica guardado e será reenviado.");
            return;
        }
        String uid = strip(req.getHeader("X-SIMUT-Uid"));
        if (uid == null) {
            Http.error(resp, 400, "missing_uid", "Falta o cabeçalho X-SIMUT-Uid. O aparelho envia o serial da placa "
                + "nele em todo POST.");
            return;
        }
        String incomingCfg = strip(req.getHeader("X-SIMUT-Cfg"));
        if (incomingCfg == null || !CFG_CRC.matcher(incomingCfg).matches()) {
            Http.error(resp, 400, "invalid_cfg", "O cabeçalho X-SIMUT-Cfg precisa ter 8 dígitos hexadecimais (o "
                + "CRC-32 da configuração do aparelho).");
            return;
        }
        if (req.getContentLengthLong() > MAX_BODY_BYTES) {
            tooLarge(resp);
            return;
        }

        Optional<DeviceRow> found = repository.findDevice(uid);
        if (found.isEmpty()) {
            String line = rejections.admit("uid-desconhecido " + req.getRemoteAddr(), "Webhook recusado: uid desconhecido "
                + Http.safe(uid) + " vindo de " + Http.safe(req.getRemoteAddr()), System.nanoTime());
            if (line != null) {
                LOG.log(Level.WARNING, line);
            }
            Http.error(resp, 404, "device_not_found", "O aparelho " + Http.safe(uid) + " não está em "
                + "simut_devices. Cadastre a linha e reinicie o Tomcat para o servidor passar a atendê-lo.");
            return;
        }
        DeviceRow device = found.get();
        if (!sourceMatches(req.getRemoteAddr(), device.host())) {
            String line = rejections.admit("origem-errada " + req.getRemoteAddr(), "Webhook recusado: " + Http.safe(uid)
                + " veio de " + Http.safe(req.getRemoteAddr()) + ", que não é o host cadastrado (" + Http.safe(device.host())
                + ")", System.nanoTime());
            if (line != null) {
                LOG.log(Level.WARNING, line);
            }
            Http.error(resp, 403, "forbidden_source", "O endereço de origem não é o host cadastrado para este "
                + "aparelho. Se o IP do aparelho mudou, corrija o host em simut_devices e reinicie o Tomcat.");
            return;
        }
        if (webhookHeaderName != null && !webhookAuthorized(req.getHeader(webhookHeaderName))) {
            String line = rejections.admit("chave-invalida " + req.getRemoteAddr(), "Webhook recusado: chave de "
                + "telemetria ausente ou inválida para " + Http.safe(uid) + " vindo de " + Http.safe(req.getRemoteAddr()),
                System.nanoTime());
            if (line != null) {
                LOG.log(Level.WARNING, line);
            }
            Http.error(resp, 401, "unauthorized", "Chave de telemetria ausente ou inválida.");
            return;
        }

        byte[] body = req.getInputStream().readNBytes(MAX_BODY_BYTES + 1);
        if (body.length > MAX_BODY_BYTES) {
            tooLarge(resp);
            return;
        }
        JsonNode root;
        try {
            root = Http.MAPPER.readTree(body);
        } catch (IOException e) {
            Http.error(resp, 400, "invalid_json", "O corpo não é um JSON válido. O aparelho em modo JSON envia um "
                + "array de registros.");
            return;
        }
        if (root == null || !root.isArray()) {
            Http.error(resp, 400, "invalid_body", "O corpo precisa ser um array JSON de registros.");
            return;
        }

        // A record that is not what the device sends is skipped, never the whole batch: the device resends a batch
        // that is not acknowledged, forever, and one bad record would hold back every record queued behind it.
        int stored;
        int skipped;
        String problem;
        if (alarmLine) {
            Parsed<AlarmEvent> parsed = parseEvents(root);
            stored = repository.saveAlarmEvents(uid, parsed.items());
            skipped = parsed.skipped();
            problem = parsed.firstProblem();
        } else {
            Parsed<Reading> parsed = parseReadings(root);
            stored = repository.saveReadings(uid, parsed.items());
            skipped = parsed.skipped();
            problem = parsed.firstProblem();
        }
        if (skipped > 0) {
            LOG.log(Level.WARNING, "Webhook de " + Http.safe(uid) + ": " + skipped + " registro(s) ignorado(s); o "
                + "primeiro: " + problem);
        }

        // Written first, equalized second: the answer below must not wait for five requests to a microcontroller.
        equalize(uid, incomingCfg, device.cfgCrc());

        ObjectNode answer = Http.MAPPER.createObjectNode();
        answer.put("status", "ok");
        answer.put("received", root.size());
        answer.put("stored", stored);
        answer.put("skipped", skipped);
        Http.json(resp, 200, answer);
    }

    /**
     * Reads the device back when its configuration CRC is not the one the database knows. The registry does the
     * bookkeeping that matters: one read at a time per device, the same read shared by calls with the same CRC, a
     * single follow-up for a different CRC, and the cooldown. The CRC saved afterwards is the one in the snapshot
     * (see {@link DeviceRepository#saveSnapshot}); when the call answers {@code false} (same CRC, or inside the
     * cooldown) nothing is saved, so the database keeps its old CRC and the next POST after the window tries again.
     */
    private void equalize(String uid, String incomingCfg, String knownCfg) {
        Consumer<DeviceSnapshot> store = snapshot -> {
            try {
                repository.saveSnapshot(uid, snapshot);
            } catch (SQLException e) {
                // Unchecked on purpose: the registry completes its future exceptionally with whatever is thrown here.
                throw new IllegalStateException("Não foi possível gravar o estado de " + uid + " no banco ("
                    + e.getMessage() + ")", e);
            }
            LOG.log(Level.INFO, "Aparelho " + uid + " equalizado: cfg " + snapshot.status().cfgCrc());
        };
        CompletableFuture<Boolean> future = registry.syncIfConfigChangedAsync(uid, incomingCfg, knownCfg, store);
        // The answer is already on its way when this fails, so the log is the only place the failure can show up.
        future.whenComplete((ran, error) -> {
            if (error != null) {
                Throwable cause = error instanceof CompletionException ce && ce.getCause() != null ? ce.getCause() : error;
                if (cause instanceof SimutException && cause.getMessage() != null
                    && cause.getMessage().contains("No SIMUT client registered")) {
                    String line = rejections.admit("nao-registrado " + uid, "Equalização de " + Http.safe(uid)
                        + " falhou: aparelho cadastrado depois da subida do Tomcat (reinicie o Tomcat para o servidor "
                        + "passar a atendê-lo).", System.nanoTime());
                    if (line != null) {
                        LOG.log(Level.WARNING, line);
                    }
                    return;
                }
                LOG.log(Level.WARNING, "Equalização de " + uid + " falhou: " + Http.describe(error));
            }
        });
    }

    private static void tooLarge(HttpServletResponse resp) throws IOException {
        Http.error(resp, 413, "payload_too_large", "O corpo passa de " + (MAX_BODY_BYTES / 1024) + " KiB, o limite "
            + "deste exemplo. Um lote real do aparelho é muito menor.");
    }

    /**
     * The device's address is the host registered for its uid, which may be a name: resolve it and accept any of its
     * addresses. Only the TCP peer address is trusted, never a header.
     */
    private static boolean sourceMatches(String remoteAddress, String host) {
        try {
            InetAddress remote = InetAddress.getByName(remoteAddress);
            for (InetAddress candidate : InetAddress.getAllByName(host)) {
                if (candidate.equals(remote)) {
                    return true;
                }
            }
        } catch (UnknownHostException e) {
            return false;
        }
        return false;
    }

    // ---- telemetry: [{"ts":1700000000,"tSTM0001":4.25,"uSTH0001":55.2}, ...] --------------------------------------

    /**
     * Keys other than {@code ts} that start with t, u, p or l and carry a finite number become readings; anything else
     * in a record is skipped, so a field the firmware adds later does not make the device resend forever.
     */
    private static Parsed<Reading> parseReadings(JsonNode records) {
        List<Reading> readings = new ArrayList<>();
        int skipped = 0;
        String first = null;
        for (int i = 0; i < records.size(); i++) {
            try {
                readings.addAll(parseRecord(records.get(i), i));
            } catch (InvalidBody e) {
                skipped++;
                first = first == null ? e.getMessage() : first;
            }
        }
        return new Parsed<>(readings, skipped, first);
    }

    /** One record: its readings, or InvalidBody when the record itself is not what the device sends. */
    private static List<Reading> parseRecord(JsonNode item, int i) throws InvalidBody {
        if (!item.isObject()) {
            throw new InvalidBody("O item " + i + " do array não é um objeto. Cada registro tem a forma "
                + "{\"ts\":<epoch>,\"t<id>\":<número>,...}.");
        }
        long ts = recordTime(item.get("ts"), i);
        List<Reading> readings = new ArrayList<>();
        for (Map.Entry<String, JsonNode> field : item.properties()) {
            String key = field.getKey();
            JsonNode value = field.getValue();
            if (key.indexOf('\0') >= 0) {
                throw new InvalidBody("O item " + i + " tem um nome de canal com caractere nulo (U+0000).");
            }
            // "ts" starts with t like a temperature channel, but it is the instant of the record.
            if (key.equals("ts") || key.length() < 2 || key.length() > MAX_CHANNEL_LENGTH
                || CHANNEL_PREFIXES.indexOf(key.charAt(0)) < 0 || !value.isNumber()) {
                continue;
            }
            double number = value.doubleValue();
            if (Double.isFinite(number)) {
                readings.add(new Reading(ts, key, number));
            }
        }
        return readings;
    }

    // ---- alarm line: schema AlarmLineEvent in openapi/simut-api.yaml ---------------------------------------------

    private static Parsed<AlarmEvent> parseEvents(JsonNode records) {
        List<AlarmEvent> events = new ArrayList<>();
        int skipped = 0;
        String first = null;
        for (int i = 0; i < records.size(); i++) {
            try {
                events.add(parseEvent(records.get(i), i));
            } catch (InvalidBody e) {
                skipped++;
                first = first == null ? e.getMessage() : first;
            }
        }
        return new Parsed<>(events, skipped, first);
    }

    /** One event, or InvalidBody when it lacks what the AlarmLineEvent schema requires. */
    private static AlarmEvent parseEvent(JsonNode item, int i) throws InvalidBody {
        if (!item.isObject()) {
            throw new InvalidBody("O item " + i + " do array não é um objeto. Cada evento segue o schema "
                + "AlarmLineEvent do contrato (ts, id, seq).");
        }
        long ts = recordTime(item.get("ts"), i);
        String id = text(item.get("id"), "id", i, MAX_CHANNEL_LENGTH, true);
        JsonNode seqNode = item.get("seq");
        if (seqNode == null || !seqNode.isIntegralNumber() || !seqNode.canConvertToInt() || seqNode.intValue() < 1) {
            throw new InvalidBody("O campo seq do item " + i + " precisa ser um inteiro maior ou igual a 1.");
        }
        // alarm, err and maint are alternatives in the schema; the first one present names the event.
        String code = "unknown";
        for (String field : List.of("alarm", "err", "maint")) {
            if (item.has(field)) {
                code = text(item.get(field), field, i, 16, true);
                break;
            }
        }
        Long until = item.has("until") ? epochSeconds(item.get("until"), "until", i) : null;
        return new AlarmEvent(ts, seqNode.intValue(), id, code,
            number(item, "val", i), number(item, "lo", i), number(item, "hi", i), until,
            item.has("user") ? text(item.get("user"), "user", i, 64, false) : null,
            // The original object, so that a field this example does not model is not lost.
            rawJson(item, i));
    }

    /**
     * PostgreSQL rejects U+0000 in UTF-8 text and {@code jsonb} columns ({@code 22P05}); skipping the record here keeps
     * one bad item from failing the whole batch with 500 on every device resend.
     */
    private static boolean containsNullChar(JsonNode node) {
        if (node.isTextual()) {
            return node.textValue().indexOf('\0') >= 0;
        }
        if (node.isObject()) {
            for (Map.Entry<String, JsonNode> entry : node.properties()) {
                if (entry.getKey().indexOf('\0') >= 0 || containsNullChar(entry.getValue())) {
                    return true;
                }
            }
        } else if (node.isArray()) {
            for (JsonNode child : node) {
                if (containsNullChar(child)) {
                    return true;
                }
            }
        }
        return false;
    }

    /**
     * Through {@link Http#MAPPER}, never {@code JsonNode.toString()}: that one writes with Jackson's internal mapper,
     * whose buffer recycler sits in a {@code ThreadLocal} of the Tomcat thread that served the request and keeps this
     * application's class loader reachable after an undeploy. Tomcat does not report it (the value is a soft
     * reference); run_e2e.py counts the class loaders and saw them pile up, one per redeploy (2026-12-09).
     */
    private static String rawJson(JsonNode item, int index) throws InvalidBody {
        if (containsNullChar(item)) {
            throw new InvalidBody("O item " + index + " contém caractere nulo (U+0000), que o banco recusa em JSONB.");
        }
        try {
            return Http.MAPPER.writeValueAsString(item);
        } catch (JsonProcessingException e) {
            throw new InvalidBody("O item " + index + " não pôde ser escrito de volta como JSON.");
        }
    }

    /** The instant of a record: an epoch no more than {@link #FUTURE_TOLERANCE_SECONDS} ahead of this server's clock. */
    private static long recordTime(JsonNode node, int index) throws InvalidBody {
        long ts = epochSeconds(node, "ts", index);
        if (ts > System.currentTimeMillis() / 1000 + FUTURE_TOLERANCE_SECONDS) {
            throw new InvalidBody("O ts do item " + index + " está mais de " + FUTURE_TOLERANCE_SECONDS / 60 + " minutos à "
                + "frente do relógio do servidor (relógio do aparelho adiantado ou envio forjado).");
        }
        return ts;
    }

    private static long epochSeconds(JsonNode node, String field, int index) throws InvalidBody {
        if (node == null || !node.isIntegralNumber() || !node.canConvertToLong()
            || node.longValue() < 0 || node.longValue() > MAX_EPOCH_SECONDS) {
            throw new InvalidBody("O campo " + field + " do item " + index + " precisa ser um inteiro de segundos "
                + "desde 1970 (epoch).");
        }
        return node.longValue();
    }

    private static String text(JsonNode node, String field, int index, int maxLength, boolean notEmpty)
        throws InvalidBody {
        if (node == null || !node.isTextual() || node.textValue().length() > maxLength
            || (notEmpty && node.textValue().isBlank()) || node.textValue().indexOf('\0') >= 0) {
            throw new InvalidBody("O campo " + field + " do item " + index + " precisa ser um texto de até "
                + maxLength + " caracteres sem caractere nulo.");
        }
        return node.textValue();
    }

    private static Double number(JsonNode item, String field, int index) throws InvalidBody {
        JsonNode node = item.get(field);
        if (node == null) {
            return null;
        }
        if (!node.isNumber() || !Double.isFinite(node.doubleValue())) {
            throw new InvalidBody("O campo " + field + " do item " + index + " precisa ser um número.");
        }
        return node.doubleValue();
    }

    private boolean webhookAuthorized(String presented) {
        if (presented == null) {
            return false;
        }
        String candidate = presented;
        if (webhookBearer) {
            if (!presented.regionMatches(true, 0, "Bearer ", 0, "Bearer ".length())) {
                return false;
            }
            candidate = presented.substring("Bearer ".length());
        }
        return MessageDigest.isEqual(candidate.getBytes(StandardCharsets.UTF_8), webhookHeaderValue);
    }

    private static String strip(String header) {
        if (header == null) {
            return null;
        }
        String stripped = header.strip();
        return stripped.isEmpty() ? null : stripped;
    }
}
