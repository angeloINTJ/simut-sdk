package com.example.simut;

import jakarta.servlet.DispatcherType;
import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import jakarta.servlet.annotation.WebFilter;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;

/**
 * Adds {@code X-Content-Type-Options: nosniff} to every response of the application, so that a browser takes the
 * {@code Content-Type} at its word and never reads an answer as a script or a page. The ERROR dispatch is mapped too:
 * the error pages of {@code web.xml} go through here as well.
 *
 * <p>{@link Http#json} sets the same header, because {@link ApiAccessFilter} answers before the chain reaches this
 * filter and the order of annotated filters is not defined.
 */
@WebFilter(filterName = "SimutNosniff", urlPatterns = "/*", dispatcherTypes = {DispatcherType.REQUEST, DispatcherType.ERROR})
public final class NosniffFilter implements Filter {

    @Override
    public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
        throws IOException, ServletException {
        if (response instanceof HttpServletResponse http) {
            http.setHeader("X-Content-Type-Options", "nosniff");
        }
        chain.doFilter(request, response);
    }
}
