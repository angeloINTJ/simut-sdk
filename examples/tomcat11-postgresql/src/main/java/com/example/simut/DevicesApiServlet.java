package com.example.simut;

import com.example.simut.DeviceRepository.DeviceRow;
import com.example.simut.DeviceRepository.SensorRow;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import io.github.angelointj.simut.SimutClient;
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.SimutException;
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
import java.sql.SQLException;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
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
 * <p>There is NO authentication here: the front's login is yours to add (a servlet Filter, container security, or the
 * reverse proxy in front of Tomcat). Anyone who can reach these URLs can change alarm limits on the devices.
 *
 * <p>After a successful PUT the database still shows the old limits until the device's next POST announces its new
 * {@code X-SIMUT-Cfg} (the webhook then reads the device back). For read-your-writes, call
 * {@code client.fetchSnapshot()} and {@code repository.saveSnapshot(...)} right after {@code updateAlarms}.
 */
@WebServlet(name = "SimutDevicesApi", urlPatterns = "/api/devices/*")
public final class DevicesApiServlet extends HttpServlet {

    private static final long serialVersionUID = 1L;
    private static final int MAX_BODY_BYTES = 4096;
    private static final Pattern SLOT = Pattern.compile("[0-9]{1,2}");

    /** The firmware's accepted range for each channel's limits (docs/MANUAL.md, "Faixas aceitas pelo firmware"). */
    private record Channel(String name, double lowest, double highest) {
    }

    private static final List<Channel> CHANNELS = List.of(
        new Channel("temp", -327.68, 327.66),
        new Channel("hum", 0.0, 102.3),
        new Channel("press", 0.0, 1638.3),
        new Channel("lux", 0.0, 167772.15));

    /** The update to send, or the reason the body cannot be turned into one. */
    private record Parsed(AlarmLimitsUpdate update, String problem) {
    }

    private transient SimutClientRegistry registry;
    private transient DeviceRepository repository;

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

        // The firmware answers 200 and applies nothing to a slot without an active sensor (the SDK documents it and
        // does not ask the device, which would cost a request). The database copy answers for free; it can be a few
        // minutes behind, and the message says so.
        List<SensorRow> sensors = repository.listSensors(uid);
        if (sensors.isEmpty()) {
            Http.error(resp, 404, "sensor_not_found", "O banco ainda não tem os sensores de " + uid + ": eles chegam "
                + "no primeiro envio do aparelho depois do cadastro. Aguarde esse envio e tente de novo.");
            return;
        }
        if (sensors.stream().noneMatch(s -> s.slot() == slot && s.active())) {
            Http.error(resp, 404, "sensor_not_found", "O slot " + slot + " não tem sensor ativo em " + uid
                + ". Consulte GET /api/devices/" + uid + "/sensors; se o sensor foi ligado há pouco, aguarde o "
                + "próximo envio do aparelho.");
            return;
        }

        SimutClient client;
        try {
            client = registry.get(uid);
        } catch (SimutException e) {
            Http.error(resp, 503, "device_not_registered", "O aparelho está em simut_devices mas não foi carregado "
                + "quando o Tomcat iniciou. Reinicie o Tomcat.");
            return;
        }
        // Any SDK exception thrown here is turned into a status by Http.fail (see the table there).
        CommitResult result = client.updateAlarms(List.of(parsed.update()));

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
     * {@code tempMin}/{@code tempMax}, {@code humMin}/..., each bound optional: the one you leave out keeps its value
     * on the device (the SDK sends it as {@code null}). Checked here because the firmware is silent about two things:
     * a minimum at or above the maximum is accepted and the maximum is rewritten to minimum + 0.1, and a value outside
     * the channel's range is refused with a bare 400 that would reach the front as 502.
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
            channels++;
        }
        if (channels == 0) {
            return new Parsed(null, "Informe ao menos um limite. Exemplo: {\"tempMin\":2.5,\"tempMax\":8.0}.");
        }
        return new Parsed(update.build(), null);
    }

    private static void deviceNotFound(HttpServletResponse resp, String uid) throws IOException {
        Http.error(resp, 404, "device_not_found", "O aparelho " + Http.safe(uid) + " não está em simut_devices.");
    }
}
