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
 *
 * @param baseUri base URI of the device, http or https, with host and port only
 * @param username service account user name
 * @param password service account password, masked by {@link #toString()}
 * @param requestTimeout timeout of each request; {@code null} means 10 seconds
 * @param maxBusyRetries retries on {@code 503 Display in use}; a negative value means 0
 * @param rebootPollInterval interval between polls while the device reboots; {@code null} means 2 seconds
 * @param rebootTimeout how long to wait for the device to come back after a reboot; {@code null} means 45 seconds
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
    /**
     * Validates the settings and fills in the defaults for the timeouts and intervals left {@code null}.
     *
     * @throws NullPointerException if {@code baseUri}, {@code username} or {@code password} is {@code null}
     * @throws IllegalArgumentException if {@code baseUri} is not http or https with host and port only,
     *     or if a timeout or an interval is zero or negative
     */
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

    /**
     * Creates a config for plain http on port 80, with the SDK defaults for timeouts and retries.
     *
     * @param host device host name or IP address
     * @param username service account user name
     * @param password service account password
     * @return the config for {@code http://host:80}
     * @throws NullPointerException if {@code host}, {@code username} or {@code password} is {@code null}
     * @throws IllegalArgumentException if {@code host} is not valid
     */
    public static SimutConfig http(String host, String username, String password) {
        return http(host, 80, username, password);
    }

    /**
     * Creates a config for plain http on the given port, with the SDK defaults for timeouts and retries.
     *
     * @param host device host name or IP address
     * @param port device port, from 1 to 65535
     * @param username service account user name
     * @param password service account password
     * @return the config for {@code http://host:port}
     * @throws NullPointerException if {@code host}, {@code username} or {@code password} is {@code null}
     * @throws IllegalArgumentException if {@code host} is not valid or {@code port} is out of range
     */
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

    /**
     * Creates a config for https on the given port, with the SDK defaults for timeouts and retries.
     *
     * @param host device host name or IP address
     * @param port device port, from 1 to 65535
     * @param username service account user name
     * @param password service account password
     * @return the config for {@code https://host:port}
     * @throws NullPointerException if {@code host}, {@code username} or {@code password} is {@code null}
     * @throws IllegalArgumentException if {@code host} is not valid or {@code port} is out of range
     */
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

    /**
     * Tells whether the base URI is https.
     *
     * @return {@code true} for https, where password changes go in plain text inside TLS;
     *     {@code false} for http, where they go as SHA-256
     */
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
