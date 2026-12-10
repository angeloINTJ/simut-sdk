package com.example.simut;

import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.FilterConfig;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import jakarta.servlet.annotation.WebFilter;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.lang.System.Logger.Level;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/**
 * Closes {@code /api/*}: a request gets through only with {@code Authorization: Bearer <token>}, where the token is the
 * value of the {@code SIMUT_API_TOKEN} environment variable of the Tomcat process.
 *
 * <p>It fails closed. A missing token, or one shorter than {@value #MIN_TOKEN_LENGTH} characters (a short secret is a
 * guessable one), does not leave the API open: every request answers {@code 503 api_auth_not_configured}, and the
 * application logs one WARNING when it starts. The webhook of the devices is not under {@code /api}, so it keeps
 * working either way.
 *
 * <p>The token is one secret shared by whoever calls (the server side of the front, or the reverse proxy that adds the
 * header); it does not tell the users of the front apart. A login for them is still yours to add. The token is never
 * written to the log.
 */
@WebFilter(filterName = "SimutApiAccess", urlPatterns = "/api/*")
public final class ApiAccessFilter implements Filter {

    static final String TOKEN_VARIABLE = "SIMUT_API_TOKEN";
    static final int MIN_TOKEN_LENGTH = 32;

    private static final System.Logger LOG = System.getLogger(ApiAccessFilter.class.getName());
    /** The scheme is case-insensitive (RFC 9110, section 11.1), the token is not. */
    private static final String SCHEME = "Bearer ";

    /** The configured token as UTF-8 bytes; {@code null} while the variable is missing or too short. */
    private byte[] expected;

    @Override
    public void init(FilterConfig config) {
        String token = SimutBootstrap.env(TOKEN_VARIABLE);
        if (token == null || token.length() < MIN_TOKEN_LENGTH) {
            expected = null;
            LOG.log(Level.WARNING, TOKEN_VARIABLE + " ausente ou com menos de " + MIN_TOKEN_LENGTH + " caracteres: a API do "
                + "front (/api/*) fica fechada e responde 503 a todo pedido até a variável ser definida no ambiente do "
                + "Tomcat e o Tomcat ser reiniciado. O webhook dos aparelhos não é afetado.");
            return;
        }
        expected = token.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
        throws IOException, ServletException {
        HttpServletRequest req = (HttpServletRequest) request;
        HttpServletResponse resp = (HttpServletResponse) response;
        byte[] token = expected;
        if (token == null) {
            Http.error(resp, 503, "api_auth_not_configured", "A API do front está fechada: o servidor não tem "
                + TOKEN_VARIABLE + " com " + MIN_TOKEN_LENGTH + " caracteres ou mais. Defina a variável no ambiente do "
                + "servidor e reinicie.");
            return;
        }
        if (!presents(req.getHeader("Authorization"), token)) {
            resp.setHeader("WWW-Authenticate", "Bearer");
            Http.error(resp, 401, "unauthorized", "O pedido não trouxe um token válido. Envie o cabeçalho "
                + "Authorization: Bearer <token da API>.");
            return;
        }
        chain.doFilter(request, response);
    }

    /**
     * Constant-time comparison: {@link MessageDigest#isEqual} does not stop at the first byte that differs, and the time
     * it takes depends only on the length of its first argument, which here is the caller's own. Both sides are the
     * UTF-8 bytes of the text; a token with characters outside ASCII is not something a header carries reliably, and
     * simply never matches (the API stays closed).
     */
    private static boolean presents(String header, byte[] expected) {
        if (header == null || !header.regionMatches(true, 0, SCHEME, 0, SCHEME.length())) {
            return false;
        }
        byte[] presented = header.substring(SCHEME.length()).getBytes(StandardCharsets.UTF_8);
        return MessageDigest.isEqual(presented, expected);
    }
}
