package com.example.simut;

import com.example.simut.DeviceRepository.DeviceRow;
import com.example.simut.DeviceRepository.SensorRow;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import io.github.angelointj.simut.SimutClient;
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.SimutException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult;
import jakarta.servlet.ServletContext;
import jakarta.servlet.ServletException;
import jakarta.servlet.annotation.WebServlet;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.lang.System.Logger.Level;
import java.sql.SQLException;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.StringJoiner;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Pattern;

/**
 * The API the React front calls. It never reaches the device from a read: lists come from the database, and only the
 * limit change goes to the device, through the registry's one client for it.
 *
 * <pre>
 * GET /api/devices
 * GET /api/devices/{uid}/sensors
 * PUT /api/devices/{uid}/sensors/{slot}/alarms   {"tempMin":2.5,"tempMax":8.0}   (also hum*, press*, lux*)
 * </pre>
 *
 * <p>{@link ApiAccessFilter} closes every {@code /api/*} request that does not carry {@code Authorization: Bearer
 * <token>} (the value of {@code SIMUT_API_TOKEN}); without that variable the API answers 503 to everything. The token is
 * one secret shared by whoever calls, so it does not tell the front's users apart: their login is still yours to add (a
 * servlet Filter, container security, or the reverse proxy in front of Tomcat).
 *
 * <p>A PUT changes limits on a physical device, so two things are done about it here. Only one runs per device at a time:
 * the others are answered {@code 429} at once. And each one that reaches the device leaves one INFO line in the log, with
 * the caller's address, the device, the slot, the limits and the outcome.
 *
 * <p>After a successful PUT the database still shows the old limits until the device's next POST announces its new
 * {@code X-SIMUT-Cfg} (the webhook then reads the device back). For read-your-writes, call
 * {@code client.fetchSnapshot()} and {@code repository.saveSnapshot(...)} right after {@code updateAlarms}.
 */
@WebServlet(name = "SimutDevicesApi", urlPatterns = "/api/devices/*")
public final class DevicesApiServlet extends HttpServlet {

    private static final long serialVersionUID = 1L;
    private static final System.Logger LOG = System.getLogger(DevicesApiServlet.class.getName());
    private static final int MAX_BODY_BYTES = 4096;
    private static final Pattern SLOT = Pattern.compile("[0-9]{1,2}");
    /** What a 429 tells the caller to wait: the firmware's usual {@code Retry-After} for "display in use". */
    private static final int BUSY_RETRY_AFTER_SEC = 5;

    /** The firmware's accepted range for each channel's limits (docs/MANUAL.md, "Faixas aceitas pelo firmware"). */
    private record Channel(String name, double lowest, double highest) {
    }

    private static final List<Channel> CHANNELS = List.of(
        new Channel("temp", -327.68, 327.66),
        new Channel("hum", 0.0, 102.3),
        new Channel("press", 0.0, 1638.3),
        new Channel("lux", 0.0, 167772.15));

    /**
     * The update to send and the limits it carries as text for the log, or the reason the body cannot be turned into
     * one ({@code problem}, with the other two {@code null}).
     */
    private record Parsed(AlarmLimitsUpdate update, String problem, String limits) {
        Parsed(AlarmLimitsUpdate update, String problem) {
            this(update, problem, null);
        }
    }

    private transient SimutClientRegistry registry;
    private transient DeviceRepository repository;
    /**
     * The uids with a PUT in flight. A uid is added only after {@code simut_devices} has it, and removed in a
     * {@code finally}, so the set never holds more than one entry per registered device.
     */
    private final transient Set<String> updating = ConcurrentHashMap.newKeySet();

    @Override
    public void init() throws ServletException {
        ServletContext context = getServletContext();
        registry = (SimutClientRegistry) context.getAttribute(SimutBootstrap.ATTR_REGISTRY);
        repository = (DeviceRepository) context.getAttribute(SimutBootstrap.ATTR_REPOSITORY);
        if (registry == null || repository == null) {
            throw new ServletException("SimutBootstrap não iniciou o registry; veja o log de início da aplicação.");
        }
    }

    @Override
    protected void service(HttpServletRequest req, HttpServletResponse resp) throws IOException {
        try {
            route(req, resp);
        } catch (SQLException e) {
            Http.sqlFailure(resp, e);
        } catch (IOException e) {
            // Reading the body of a request that stalls or is cut off throws here; see Http.ioFailure.
            Http.ioFailure(resp, e);
        } catch (RuntimeException e) {
            Http.fail(resp, e);
        }
    }

    private void route(HttpServletRequest req, HttpServletResponse resp) throws IOException, SQLException {
        String info = req.getPathInfo();
        String[] parts = info == null || info.equals("/") ? new String[0] : info.substring(1).split("/", -1);
        String method = req.getMethod();
        if (parts.length == 0) {
            if (!allow(resp, method, "GET")) {
                return;
            }
            listDevices(resp);
        } else if (parts.length == 2 && parts[1].equals("sensors")) {
            if (!allow(resp, method, "GET")) {
                return;
            }
            listSensors(resp, parts[0]);
        } else if (parts.length == 4 && parts[1].equals("sensors") && parts[3].equals("alarms")) {
            if (!allow(resp, method, "PUT")) {
                return;
            }
            putAlarms(req, resp, parts[0], parts[2]);
        } else {
            Http.error(resp, 404, "not_found", "Rota desconhecida. Use GET /api/devices, "
                + "GET /api/devices/{uid}/sensors ou PUT /api/devices/{uid}/sensors/{slot}/alarms.");
        }
    }

    private static boolean allow(HttpServletResponse resp, String method, String allowed) throws IOException {
        if (allowed.equals(method)) {
            return true;
        }
        resp.setHeader("Allow", allowed);
        Http.error(resp, 405, "method_not_allowed", "Esta rota só aceita " + allowed + ".");
        return false;
    }

    private void listDevices(HttpServletResponse resp) throws IOException, SQLException {
        ArrayNode out = Http.MAPPER.createArrayNode();
        for (DeviceRow d : repository.listDevices()) {
            ObjectNode node = out.addObject();
            node.put("uid", d.uid());
            node.put("host", d.host());
            node.put("port", d.port());
            node.put("useHttps", d.useHttps());
            node.put("cfgCrc", d.cfgCrc());
            node.put("firmwareVersion", d.firmwareVersion());
            node.put("lastSyncAt", d.lastSyncAt() == null ? null : d.lastSyncAt().toString());
        }
        Http.json(resp, 200, out);
    }

    private void listSensors(HttpServletResponse resp, String uid) throws IOException, SQLException {
        if (repository.findDevice(uid).isEmpty()) {
            deviceNotFound(resp, uid);
            return;
        }
        ArrayNode out = Http.MAPPER.createArrayNode();
        for (SensorRow s : repository.listSensors(uid)) {
            ObjectNode node = out.addObject();
            node.put("slot", s.slot());
            node.put("active", s.active());
            node.put("typeCode", s.typeCode());
            node.put("typeName", s.typeName());
            node.put("hwId", s.hwId());
            node.put("rom", s.rom());
            node.put("name", s.friendlyName());
            node.put("alarmsActive", s.alarmsActive());
            node.put("maintRemainingSec", s.maintRemainingSec());
            node.set("limits", Http.MAPPER.readTree(s.limitsJson()));
        }
        Http.json(resp, 200, out);
    }

    private void putAlarms(HttpServletRequest req, HttpServletResponse resp, String uid, String slotText)
        throws IOException, SQLException {
        Optional<DeviceRow> device = repository.findDevice(uid);
        if (device.isEmpty()) {
            deviceNotFound(resp, uid);
            return;
        }
        // The SDK already runs one request at a time per device, but it makes the others wait for the lock, asleep
        // between the retries of a busy display: each waiting PUT would hold a Tomcat thread, the same threads the
        // webhook needs (the security review of 2026-12-10 measured 45.5 s for a webhook behind 260 parallel PUTs).
        // So a PUT that finds another one running for the device is turned away at once, without a thread to wait.
        if (!updating.add(uid)) {
            resp.setHeader("Retry-After", Integer.toString(BUSY_RETRY_AFTER_SEC));
            Http.error(resp, 429, "device_busy", "Outra alteração de limites deste aparelho está em andamento. "
                + "Tente de novo em " + BUSY_RETRY_AFTER_SEC + " s.");
            return;
        }
        try {
            updateAlarms(req, resp, uid, slotText);
        } finally {
            updating.remove(uid);
        }
    }

    private void updateAlarms(HttpServletRequest req, HttpServletResponse resp, String uid, String slotText)
        throws IOException, SQLException {
        if (!Http.isJson(req.getContentType())) {
            Http.error(resp, 415, "unsupported_media_type", "Envie o corpo como JSON (Content-Type: "
                + "application/json).");
            return;
        }
        if (!SLOT.matcher(slotText).matches() || Integer.parseInt(slotText) > 15) {
            Http.error(resp, 400, "invalid_slot", "O slot precisa ser um inteiro de 0 a 15.");
            return;
        }
        int slot = Integer.parseInt(slotText);

        byte[] raw = req.getInputStream().readNBytes(MAX_BODY_BYTES + 1);
        if (raw.length > MAX_BODY_BYTES) {
            Http.error(resp, 413, "payload_too_large", "O corpo passa de " + MAX_BODY_BYTES + " bytes.");
            return;
        }
        JsonNode body;
        try {
            body = Http.MAPPER.readTree(raw);
        } catch (IOException e) {
            Http.error(resp, 400, "invalid_body", "O corpo não é um JSON válido. Exemplo: "
                + "{\"tempMin\":2.5,\"tempMax\":8.0}.");
            return;
        }
        Parsed parsed = parseAlarms(body, slot);
        if (parsed.update() == null) {
            Http.error(resp, 400, "invalid_body", parsed.problem());
            return;
        }

        // Check the registry before reading sensors from the database: a device inserted into simut_devices after
        // startup has no client in the registry yet, and waiting for its first webhook will not register it.
        SimutClient client;
        try {
            client = registry.get(uid);
        } catch (SimutException e) {
            Http.error(resp, 503, "device_not_registered", "O aparelho está em simut_devices mas não foi carregado "
                + "quando o Tomcat iniciou. Reinicie o Tomcat.");
            return;
        }

        // The firmware answers 200 and applies nothing to a slot without an active sensor (the SDK documents it and
        // does not ask the device, which would cost a request). The database copy answers for free; it can be a few
        // minutes behind, and the message says so.
        List<SensorRow> sensors = repository.listSensors(uid);
        if (sensors.isEmpty()) {
            Http.error(resp, 404, "sensor_not_found", "O banco ainda não tem os sensores de " + uid + ": eles chegam "
                + "no primeiro envio do aparelho depois do cadastro. Aguarde esse envio e tente de novo.");
            return;
        }
        Optional<SensorRow> target = sensors.stream().filter(s -> s.slot() == slot && s.active()).findFirst();
        if (target.isEmpty()) {
            Http.error(resp, 404, "sensor_not_found", "O slot " + slot + " não tem sensor ativo em " + uid
                + ". Consulte GET /api/devices/" + uid + "/sensors; se o sensor foi ligado há pouco, aguarde o "
                + "próximo envio do aparelho.");
            return;
        }
        String singleBoundProblem = validateAgainstStoredLimits(body, target.get().limitsJson());
        if (singleBoundProblem != null) {
            Http.error(resp, 400, "invalid_body", singleBoundProblem);
            return;
        }
        // From here the device is asked. The audit line is written before the answer to the caller, so that a caller
        // that is gone by then (and an exception below) cannot leave a change without its line.
        CommitResult result;
        try {
            result = client.updateAlarms(List.of(parsed.update()));
        } catch (RuntimeException e) {
            audit(req, uid, slot, parsed.limits(), outcomeOf(e));
            throw e; // service() turns any SDK exception into a status with Http.fail (see the table there)
        }
        audit(req, uid, slot, parsed.limits(), "aplicado");

        ObjectNode answer = Http.MAPPER.createObjectNode();
        answer.put("status", result.status());
        answer.put("reboot", result.reboot());
        ArrayNode applied = answer.putArray("applied");
        for (String field : result.applied()) {
            applied.add(field);
        }
        // creds is left out on purpose: it carries one-time passwords and has no place in an answer to a browser.
        Http.json(resp, 200, answer);
    }

    /**
     * One INFO line for each PUT that reached a device: who (the TCP peer, which behind a reverse proxy is the proxy
     * unless Tomcat's {@code RemoteIpValve} is configured), which device and slot, the limits asked and what happened.
     * What came from the request goes through {@link Http#safe}: a line break in a path segment or in a forwarded
     * address must not write a fake line in the log.
     */
    private static void audit(HttpServletRequest req, String uid, int slot, String limits, String outcome) {
        LOG.log(Level.INFO, "PUT de limites de alarme: origem=" + Http.safe(req.getRemoteAddr()) + " uid=" + Http.safe(uid)
            + " slot=" + slot + " limites=" + limits + " resultado=" + outcome);
    }

    private static String outcomeOf(RuntimeException failure) {
        if (failure instanceof SimutRejectedException rejected) {
            // 200 from the device with fields in "rejected": what it accepted WAS applied (see Http.fail).
            return "aplicado em parte, recusados " + Http.safe(String.join(",", rejected.getRejectedFields()));
        }
        return "falhou: " + failure.getClass().getSimpleName();
    }

    /**
     * {@code tempMin}/{@code tempMax}, {@code humMin}/..., each bound optional: the one you leave out keeps its value
     * on the device (the SDK sends it as {@code null}). Checked here because the firmware is silent about two things:
     * a minimum at or above the maximum is accepted and the maximum is rewritten to minimum + 0.1, and a value outside
     * the channel's range is refused with a bare 400 that would reach the front as 502. When only one bound is sent,
     * {@link #validateAgainstStoredLimits(JsonNode, String)} checks it against the stored opposite bound once the
     * sensor row is loaded.
     */
    private static Parsed parseAlarms(JsonNode body, int slot) {
        if (body == null || !body.isObject()) {
            return new Parsed(null, "O corpo precisa ser um objeto JSON. Exemplo: {\"tempMin\":2.5,\"tempMax\":8.0}.");
        }
        Set<String> allowed = new HashSet<>();
        for (Channel c : CHANNELS) {
            allowed.add(c.name() + "Min");
            allowed.add(c.name() + "Max");
        }
        for (String field : (Iterable<String>) body::fieldNames) {
            if (!allowed.contains(field)) {
                return new Parsed(null, "Campo desconhecido: " + Http.safe(field) + ". Os aceitos são "
                    + String.join(", ", allowed.stream().sorted().toList()) + ".");
            }
        }
        AlarmLimitsUpdate.Builder update = AlarmLimitsUpdate.forSlot(slot);
        StringJoiner limitsText = new StringJoiner(",");
        int channels = 0;
        for (Channel c : CHANNELS) {
            JsonNode min = body.get(c.name() + "Min");
            JsonNode max = body.get(c.name() + "Max");
            if (min == null && max == null) {
                continue;
            }
            for (JsonNode bound : new JsonNode[] {min, max}) {
                if (bound != null && (!bound.isNumber() || bound.doubleValue() < c.lowest()
                    || bound.doubleValue() > c.highest())) {
                    return new Parsed(null, "Os limites de " + c.name() + " precisam ser números entre " + c.lowest()
                        + " e " + c.highest() + ".");
                }
            }
            if (min != null && max != null && Float.compare((float) min.doubleValue(), (float) max.doubleValue()) >= 0) {
                return new Parsed(null, c.name() + "Min precisa ser menor que " + c.name() + "Max.");
            }
            ChannelLimit limit = new ChannelLimit(min == null ? null : min.doubleValue(),
                max == null ? null : max.doubleValue());
            switch (c.name()) {
                case "temp" -> update.temp(limit);
                case "hum" -> update.hum(limit);
                case "press" -> update.press(limit);
                default -> update.lux(limit);
            }
            // Numbers the checks above accepted, written back as text for the audit line (safe() is belt and braces).
            if (min != null) {
                limitsText.add(c.name() + "Min=" + Http.safe(Double.toString(min.doubleValue())));
            }
            if (max != null) {
                limitsText.add(c.name() + "Max=" + Http.safe(Double.toString(max.doubleValue())));
            }
            channels++;
        }
        if (channels == 0) {
            return new Parsed(null, "Informe ao menos um limite. Exemplo: {\"tempMin\":2.5,\"tempMax\":8.0}.");
        }
        return new Parsed(update.build(), null, limitsText.toString());
    }

    /**
     * Completes a single-sided channel update with the opposite limit stored in the database and applies the same
     * {@code float} comparison as {@link #parseAlarms}, preventing the firmware from silently rewriting the untouched
     * bound to {@code min + 0.1} (or {@code max - 0.1}).
     */
    private static String validateAgainstStoredLimits(JsonNode body, String limitsJson) {
        if (limitsJson == null || limitsJson.isBlank()) {
            return null;
        }
        JsonNode storedLimits;
        try {
            storedLimits = Http.MAPPER.readTree(limitsJson);
        } catch (IOException e) {
            return null;
        }
        if (storedLimits == null || !storedLimits.isObject()) {
            return null;
        }
        for (Channel c : CHANNELS) {
            JsonNode min = body.get(c.name() + "Min");
            JsonNode max = body.get(c.name() + "Max");
            if ((min == null) == (max == null)) {
                continue;
            }
            JsonNode storedChannel = storedLimits.get(c.name());
            if (storedChannel == null || !storedChannel.isObject()) {
                continue;
            }
            if (min != null) {
                JsonNode storedMax = storedChannel.get("max");
                if (storedMax != null && storedMax.isNumber()
                    && Float.compare((float) min.doubleValue(), (float) storedMax.doubleValue()) >= 0) {
                    return c.name() + "Min precisa ser menor que o " + c.name() + "Max guardado ("
                        + storedMax.doubleValue() + ").";
                }
            } else {
                JsonNode storedMin = storedChannel.get("min");
                if (storedMin != null && storedMin.isNumber()
                    && Float.compare((float) storedMin.doubleValue(), (float) max.doubleValue()) >= 0) {
                    return c.name() + "Max precisa ser maior que o " + c.name() + "Min guardado ("
                        + storedMin.doubleValue() + ").";
                }
            }
        }
        return null;
    }

    private static void deviceNotFound(HttpServletResponse resp, String uid) throws IOException {
        Http.error(resp, 404, "device_not_found", "O aparelho " + Http.safe(uid) + " não está em simut_devices.");
    }
}
