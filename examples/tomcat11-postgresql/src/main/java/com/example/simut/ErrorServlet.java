package com.example.simut;

import jakarta.servlet.DispatcherType;
import jakarta.servlet.RequestDispatcher;
import jakarta.servlet.annotation.WebServlet;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;

/**
 * The page behind every {@code <error-page>} of {@code WEB-INF/web.xml}: what the container reports for itself (a route
 * nobody maps, a method the default servlet refuses, an exception that escaped a servlet) goes out as the same
 * {@code {"error":"<code>","message":"<text>"}} body as the rest of the API.
 *
 * <p>It writes the status and a fixed text, never the exception or its message: Tomcat's own page prints the stack
 * trace and the server version, which is what this servlet exists to keep from the client. The detail of an exception
 * is in the log, where the container writes it.
 */
@WebServlet(name = "SimutErrors", urlPatterns = "/errors")
public final class ErrorServlet extends HttpServlet {

    private static final long serialVersionUID = 1L;

    private static final String NOT_FOUND = "Rota desconhecida. Use GET /api/devices, GET /api/devices/{uid}/sensors "
        + "ou PUT /api/devices/{uid}/sensors/{slot}/alarms.";

    /** Any method: the container dispatches the error with the method of the request that failed. */
    @Override
    protected void service(HttpServletRequest req, HttpServletResponse resp) throws IOException {
        Object attribute = req.getAttribute(RequestDispatcher.ERROR_STATUS_CODE);
        int status = attribute instanceof Integer code ? code : 0;
        if (req.getDispatcherType() != DispatcherType.ERROR || status < 400) {
            // Someone asked for /errors itself: there is no error to report, so for them it is a route that is not there.
            Http.error(resp, 404, "not_found", NOT_FOUND);
            return;
        }
        switch (status) {
            case 400 -> Http.error(resp, status, "bad_request", "O servidor não entendeu o pedido. Confira o endereço, "
                + "os cabeçalhos e o corpo, e envie de novo.");
            case 401 -> Http.error(resp, status, "unauthorized", "O pedido não trouxe um token válido.");
            case 403 -> Http.error(resp, status, "forbidden", "O servidor recusou o pedido.");
            case 404 -> Http.error(resp, status, "not_found", NOT_FOUND);
            case 405 -> Http.error(resp, status, "method_not_allowed", "Este endereço não aceita esse método. Confira "
                + "a chamada.");
            default -> {
                if (status >= 500) {
                    Http.error(resp, status, "internal_error", "Erro interno do servidor. Procure o horário desta "
                        + "chamada no log do servidor.");
                } else {
                    Http.error(resp, status, "bad_request", "O servidor não aceitou o pedido. Confira o endereço, os "
                        + "cabeçalhos e o corpo, e envie de novo.");
                }
            }
        }
    }
}
