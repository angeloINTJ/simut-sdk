package com.example.simut;

import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.StreamReadConstraints;
import com.fasterxml.jackson.core.util.JsonRecyclerPools;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import io.github.angelointj.simut.SimutException;
import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.SimutException.SimutPasswordChangeRequiredException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.lang.System.Logger.Level;
import java.net.SocketTimeoutException;
import java.net.http.HttpTimeoutException;
import java.sql.SQLException;
import java.sql.SQLTransientException;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;

/**
 * JSON plumbing shared by the two servlets: one mapper, the error body {@code {"error":"<code>","message":"<text>"}}
 * and the single place where an exception becomes an HTTP status.
 */
final class Http {

    private static final System.Logger LOG = System.getLogger(Http.class.getName());

    /** Device statuses that depend on the request, passed to the front as they are (docs/MANUAL.md §7). */
    private static final java.util.Set<Integer> REQUEST_DEPENDENT = java.util.Set.of(400, 404, 422, 429);

    /**
     * Thread-safe once built, so one instance serves every request. Two choices are about the web application's
     * lifetime and the size of what the network can send us:
     * <ul>
     *   <li>the concurrent-deque recycler pool replaces Jackson's default, which parks buffers in a {@code ThreadLocal}
     *       of Tomcat's request threads. Those threads outlive the application, so each redeploy would leave a
     *       buffer that keeps the old class loader reachable. Tomcat does not report it (the value is a soft
     *       reference); run_e2e.py counts the class loaders after each undeploy. So everything that reads or
     *       writes JSON goes through this mapper, and {@code JsonNode.toString()}, which does not, is never used;</li>
     *   <li>nesting is capped at 8: the webhook body comes from a network peer that is not authenticated, and a real
     *       payload never goes deeper than 3.</li>
     * </ul>
     */
    static final ObjectMapper MAPPER = new ObjectMapper(JsonFactory.builder()
        .recyclerPool(JsonRecyclerPools.newConcurrentDequePool())
        .streamReadConstraints(StreamReadConstraints.builder().maxNestingDepth(8).build())
        .build());

    private Http() {
    }

    static void json(HttpServletResponse resp, int status, JsonNode body) throws IOException {
        byte[] bytes = MAPPER.writeValueAsBytes(body);
        resp.setStatus(status);
        resp.setContentType("application/json");
        resp.setCharacterEncoding("UTF-8");
        // Device state changes under the client's feet; a cached answer would show limits that are already gone.
        resp.setHeader("Cache-Control", "no-store");
        // NosniffFilter adds this to every response; it is set here as well because ApiAccessFilter answers before the
        // chain reaches that filter, and the order of annotated filters is not defined.
        resp.setHeader("X-Content-Type-Options", "nosniff");
        resp.setContentLength(bytes.length);
        resp.getOutputStream().write(bytes);
    }

    static ObjectNode errorBody(String code, String message) {
        ObjectNode body = MAPPER.createObjectNode();
        body.put("error", code);
        body.put("message", message);
        return body;
    }

    static void error(HttpServletResponse resp, int status, String code, String message) throws IOException {
        json(resp, status, errorBody(code, message));
    }

    /**
     * The client stopped sending (a body that stalls until the connector's timeout) or is gone. An {@code IOException}
     * that escapes {@code service()} makes Tomcat answer with its own HTML page, which carries a stack trace and the
     * server version; answered here, the client gets a JSON 400 and the log one line without the stack. Once the
     * response is committed nothing can be answered, and the exception goes on to the container.
     *
     * <p>The answer is flushed on purpose. A failed read leaves the request in error, and Tomcat's ErrorReportValve then
     * replaces whatever is still in the response buffer with its own page; it leaves alone only a response that already
     * wrote bytes. Without the flush the JSON is built and never sent (found with the stalled-body check of run_e2e.py).
     */
    static void ioFailure(HttpServletResponse resp, IOException failure) throws IOException {
        LOG.log(Level.WARNING, "Falha de E/S com o cliente: " + safe(describe(failure)));
        if (resp.isCommitted()) {
            throw failure;
        }
        resp.resetBuffer();
        error(resp, 400, "invalid_body", "O corpo do pedido não chegou inteiro ou a conexão caiu. Envie o corpo "
            + "completo de uma vez e tente de novo.");
        resp.flushBuffer();
    }

    /** Only the media type counts: {@code application/json; charset=utf-8} is JSON too. */
    static boolean isJson(String contentType) {
        if (contentType == null) {
            return false;
        }
        int semicolon = contentType.indexOf(';');
        String mediaType = (semicolon < 0 ? contentType : contentType.substring(0, semicolon)).strip();
        return "application/json".equalsIgnoreCase(mediaType);
    }

    /**
     * Text that came from the network, made safe for a log line: a header is attacker-controlled, and a line break in
     * it would let a caller write a fake log entry. Control and non-ASCII characters become {@code ?}, and the length
     * is cut.
     */
    static String safe(String text) {
        if (text == null) {
            return "null";
        }
        int length = Math.min(text.length(), 48);
        StringBuilder out = new StringBuilder(length + 3);
        for (int i = 0; i < length; i++) {
            char c = text.charAt(i);
            out.append(c >= 0x20 && c < 0x7F ? c : '?');
        }
        if (text.length() > length) {
            out.append("...");
        }
        return out.toString();
    }

    /** {@code Class: message <- Class: message ...} down the cause chain. The SDK never puts the password in a message. */
    static String describe(Throwable failure) {
        StringBuilder out = new StringBuilder();
        for (Throwable t = unwrap(failure); t != null; t = t.getCause()) {
            if (out.length() > 0) {
                out.append(" <- ");
            }
            out.append(t.getClass().getSimpleName()).append(": ").append(t.getMessage());
            if (t.getCause() == t) {
                break;
            }
        }
        return out.toString();
    }

    private static Throwable unwrap(Throwable failure) {
        Throwable t = failure;
        while ((t instanceof CompletionException || t instanceof ExecutionException) && t.getCause() != null) {
            t = t.getCause();
        }
        return t;
    }

    private static boolean isTimeout(Throwable failure) {
        for (Throwable t = failure; t != null; t = t.getCause()) {
            if (t instanceof HttpTimeoutException || t instanceof SocketTimeoutException) {
                return true;
            }
            if (t.getCause() == t) {
                break;
            }
        }
        return false;
    }

    /**
     * The one table that turns what the SDK throws into what the React front sees.
     *
     * <p>Everything that comes from the service account (login refused, password change pending, a permission it
     * lacks, a device error) is {@code 502}, never {@code 401} or {@code 403}: for the front, 401 means "the session
     * of YOUR user expired" and sends the operator to the login page, which cannot fix a server configuration
     * problem. Only the device statuses that depend on the request (400, 404, 422, 429) reach the front as they are.
     */
    static void fail(HttpServletResponse resp, Throwable failure) throws IOException {
        Throwable t = unwrap(failure);
        if (t instanceof IllegalArgumentException) {
            // The SDK refuses a value before sending anything to the device (slot range, limit format, ...).
            error(resp, 400, "invalid_value", "O SDK recusou o valor antes de enviar ao aparelho (" + t.getMessage()
                + "). Corrija o valor e envie de novo.");
        } else if (t instanceof SimutRejectedException rejected) {
            // 200 from the device with fields in "rejected": what it accepted WAS applied (see updateAlarms).
            ObjectNode body = errorBody("rejected", "O aparelho aplicou o que aceitou e recusou os campos de rejected. "
                + "Confira os valores desses campos e envie só o que falta.");
            ArrayNode fields = body.putArray("rejected");
            for (String field : rejected.getRejectedFields()) {
                fields.add(field);
            }
            json(resp, 422, body);
        } else if (t instanceof SimutBusyException busy) {
            int seconds = Math.max(1, busy.getRetryAfterSec());
            resp.setHeader("Retry-After", Integer.toString(seconds));
            error(resp, 503, "device_busy", "Alguém está usando o display do aparelho e ele bloqueia escritas. "
                + "Tente de novo em " + seconds + " s.");
        } else if (t instanceof SimutPasswordChangeRequiredException) {
            LOG.log(Level.ERROR, "Conta de serviço com troca de senha pendente: " + describe(t));
            error(resp, 502, "device_password_change_required", "A conta de serviço do servidor ainda tem senha "
                + "temporária no aparelho. Troque a senha dela no aparelho e atualize SIMUT_SERVICE_PASSWORD. "
                + "Não é um problema da sessão do usuário.");
        } else if (t instanceof SimutAuthException auth) {
            LOG.log(Level.ERROR, "Aparelho recusou a conta de serviço: " + describe(t));
            String lock = auth.getLockSec() > 0
                ? " O aparelho bloqueou o IP do servidor por " + auth.getLockSec() + " s." : "";
            error(resp, 502, "device_auth_failed", "O aparelho recusou a conta de serviço do servidor (HTTP "
                + auth.getStatusCode() + ")." + lock + " Confira SIMUT_SERVICE_USER, SIMUT_SERVICE_PASSWORD e as "
                + "permissões da conta no aparelho. Não é um problema da sessão do usuário.");
        } else if (t instanceof SimutApiException api && REQUEST_DEPENDENT.contains(api.getStatusCode())) {
            // 400, 404, 422 and 429 depend on what was asked: the front can correct the request or try later.
            LOG.log(Level.WARNING, "Aparelho recusou o pedido: " + describe(t));
            error(resp, api.getStatusCode(), "device_refused", "O aparelho recusou o pedido (HTTP "
                + api.getStatusCode() + "). Confira os valores enviados e tente de novo.");
        } else if (t instanceof SimutApiException api) {
            // 403 (a permission the service account lacks) and 5xx are the server's to fix, never the user's session.
            LOG.log(Level.ERROR, "Aparelho recusou o pedido do servidor: " + describe(t));
            error(resp, 502, "device_api_error", "O aparelho recusou o pedido do servidor (HTTP "
                + api.getStatusCode() + "). Confira as permissões da conta de serviço e a versão do firmware; o "
                + "detalhe está no log do Tomcat.");
        } else if (t instanceof SimutException) {
            LOG.log(Level.WARNING, "Falha ao falar com o aparelho: " + describe(t));
            if (isTimeout(t)) {
                error(resp, 504, "device_timeout", "O aparelho não respondeu a tempo. Confira se ele está ligado e "
                    + "na rede, e tente de novo.");
            } else {
                error(resp, 502, "device_unreachable", "O servidor não conseguiu falar com o aparelho (rede, "
                    + "reinício em andamento ou resposta inválida). Confira o host e a porta em simut_devices e "
                    + "tente de novo.");
            }
        } else if (t instanceof SQLException sql) {
            sqlFailure(resp, sql);
        } else {
            internalError(resp, t);
        }
    }

    /**
     * A database that is down, full or too slow is {@code 503}: the device keeps its batch and sends it again, and
     * the caller can try later. Anything else (a constraint, a missing table) is a defect, {@code 500}.
     */
    static void sqlFailure(HttpServletResponse resp, SQLException failure) throws IOException {
        String state = failure.getSQLState();
        // DBCP2 reports an exhausted pool or a refused connection without a SQLState.
        boolean unavailable = failure instanceof SQLTransientException || state == null
            || state.startsWith("08") || state.startsWith("53") || state.startsWith("57");
        LOG.log(Level.ERROR, "Falha de banco (SQLState " + state + "): " + failure.getMessage());
        if (unavailable) {
            resp.setHeader("Retry-After", "5");
            error(resp, 503, "database_unavailable", "O banco de dados não respondeu a tempo e nada foi gravado. "
                + "Tente de novo em instantes; se persistir, confira o PostgreSQL e o pool jdbc/simut.");
        } else {
            error(resp, 500, "internal_error", "Erro interno ao gravar no banco. Procure o horário desta chamada "
                + "no log do Tomcat.");
        }
    }

    static void internalError(HttpServletResponse resp, Throwable failure) throws IOException {
        LOG.log(Level.ERROR, "Erro interno: " + describe(failure), failure);
        error(resp, 500, "internal_error", "Erro interno do servidor. Procure o horário desta chamada no log do "
            + "Tomcat.");
    }
}
