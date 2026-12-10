package io.github.angelointj.simut.model;

import java.net.URI;
import java.net.URISyntaxException;
import java.time.Duration;
import java.util.Objects;

/**
 * Connection and retry settings for a single SIMUT device.
 *
 * <p>{@link #toString()} masks {@code password}: the auto-generated record {@code toString()} would
 * otherwise leak the service-account password into application logs (e.g. {@code catalina.out}).
 */
public record SimutConfig(
    URI baseUri,
    String username,
    String password,
    Duration requestTimeout,
    int maxBusyRetries,
    Duration rebootPollInterval,
    Duration rebootTimeout
) {
    public SimutConfig {
        Objects.requireNonNull(baseUri, "baseUri is required");
        Objects.requireNonNull(username, "username is required");
        Objects.requireNonNull(password, "password is required");
        validateBaseUri(baseUri);
        requestTimeout = requestTimeout != null ? requestTimeout : Duration.ofSeconds(10);
        // HttpClient refuses a zero or negative timeout with IllegalArgumentException, but only at the first
        // request (or in new SimutClient(config)), far from the configuration mistake; refuse it here instead.
        requirePositive(requestTimeout, "requestTimeout");
        if (maxBusyRetries < 0) maxBusyRetries = 0;
        rebootPollInterval = rebootPollInterval != null ? rebootPollInterval : Duration.ofSeconds(2);
        // A zero interval would turn waitForOnline into a busy loop of HTTP requests against a rebooting device.
        requirePositive(rebootPollInterval, "rebootPollInterval");
        rebootTimeout = rebootTimeout != null ? rebootTimeout : Duration.ofSeconds(45);
        // Zero is refused too: waitForOnline(null) falls back to this value, and a zero budget gave up without a single
        // request, after the commit that asked for the wait had already been applied.
        requirePositive(rebootTimeout, "rebootTimeout");
    }

    private static void requirePositive(Duration d, String name) {
        if (d.isZero() || d.isNegative()) {
            throw new IllegalArgumentException(name + " must be positive: " + d);
        }
    }

    public static SimutConfig http(String host, String username, String password) {
        return http(host, 80, username, password);
    }

    public static SimutConfig http(String host, int port, String username, String password) {
        return new SimutConfig(
            buildUri("http", host, port),
            username,
            password,
            Duration.ofSeconds(10),
            3,
            Duration.ofSeconds(2),
            Duration.ofSeconds(45)
        );
    }

    public static SimutConfig https(String host, int port, String username, String password) {
        return new SimutConfig(
            buildUri("https", host, port),
            username,
            password,
            Duration.ofSeconds(10),
            3,
            Duration.ofSeconds(2),
            Duration.ofSeconds(45)
        );
    }

    public boolean isHttps() {
        return "https".equalsIgnoreCase(baseUri.getScheme());
    }

    @Override
    public String toString() {
        return "SimutConfig[baseUri=" + baseUri
            + ", username=" + username
            + ", password=***"
            + ", requestTimeout=" + requestTimeout
            + ", maxBusyRetries=" + maxBusyRetries
            + ", rebootPollInterval=" + rebootPollInterval
            + ", rebootTimeout=" + rebootTimeout + "]";
    }

    /**
     * Builds the base URI with the multi-argument {@link URI} constructor instead of string concatenation,
     * so IPv6 literals get their mandatory brackets and characters such as {@code /}, {@code @} or {@code ?}
     * in {@code host} cannot smuggle a path, user-info or query into the device address.
     */
    private static URI buildUri(String scheme, String host, int port) {
        Objects.requireNonNull(host, "host is required");
        if (host.isBlank() || host.indexOf('/') >= 0 || host.indexOf('@') >= 0
            || host.indexOf('?') >= 0 || host.indexOf('#') >= 0) {
            throw new IllegalArgumentException("Invalid SIMUT host: " + host);
        }
        if (port < 1 || port > 65535) {
            throw new IllegalArgumentException("Port out of range (1..65535): " + port);
        }
        try {
            return new URI(scheme, null, host, port, null, null, null);
        } catch (URISyntaxException e) {
            throw new IllegalArgumentException("Invalid SIMUT host: " + host, e);
        }
    }

    // SimutClient resolves absolute paths ("/api/...") against baseUri, so any base path would be silently
    // dropped; user-info would be sent nowhere useful. Reject both instead of failing in surprising ways.
    private static void validateBaseUri(URI uri) {
        String scheme = uri.getScheme();
        if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) {
            throw new IllegalArgumentException("baseUri scheme must be http or https: " + uri);
        }
        if (uri.getHost() == null || uri.getHost().isEmpty()) {
            throw new IllegalArgumentException("baseUri must contain a host: " + uri);
        }
        if (uri.getRawUserInfo() != null) {
            throw new IllegalArgumentException("baseUri must not contain user-info; use username/password");
        }
        String path = uri.getRawPath();
        if ((path != null && !path.isEmpty() && !"/".equals(path)) || uri.getRawQuery() != null
            || uri.getRawFragment() != null) {
            throw new IllegalArgumentException("baseUri must not contain a path, query or fragment: " + uri);
        }
    }
}
