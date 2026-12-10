package com.example.simut;

import com.example.simut.DeviceRepository.DeviceRow;
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.model.SimutConfig;
import jakarta.servlet.ServletContext;
import jakarta.servlet.ServletContextEvent;
import jakarta.servlet.ServletContextListener;
import jakarta.servlet.annotation.WebListener;
import java.lang.System.Logger.Level;
import java.sql.SQLException;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import javax.naming.InitialContext;
import javax.naming.NamingException;
import javax.sql.DataSource;

/**
 * Owns the application's one {@link SimutClientRegistry}: creates it with the devices of {@code simut_devices} when
 * the context starts and closes everything it opened when the context stops (undeploy, redeploy or Tomcat shutdown).
 * The devices are read once, here; a row added to {@code simut_devices} later is picked up at the next start.
 */
@WebListener
public final class SimutBootstrap implements ServletContextListener {

    static final String ATTR_REGISTRY = "com.example.simut.registry";
    static final String ATTR_REPOSITORY = "com.example.simut.repository";

    private static final System.Logger LOG = System.getLogger(SimutBootstrap.class.getName());

    /** Read from the environment of the Tomcat process; see simut.env.example. */
    private static final List<String> REQUIRED_ENV = List.of(
        "SIMUT_DB_URL", "SIMUT_DB_USER", "SIMUT_DB_PASSWORD", "SIMUT_SERVICE_USER", "SIMUT_SERVICE_PASSWORD");

    private ExecutorService executor;
    private SimutClientRegistry registry;

    @Override
    public void contextInitialized(ServletContextEvent event) {
        // The database variables are consumed by META-INF/context.xml, and Tomcat leaves an unset ${NAME} as plain
        // text instead of failing. Without this check the application would start and fail later, on the first query,
        // with an error about a URL that reads "${SIMUT_DB_URL}".
        List<String> missing = REQUIRED_ENV.stream().filter(name -> env(name) == null).toList();
        if (!missing.isEmpty()) {
            throw new IllegalStateException("Configuração ausente: defina " + String.join(", ", missing)
                + " no ambiente do Tomcat (EnvironmentFile= do systemd; o modelo é o simut.env.example) e reinicie "
                + "o Tomcat.");
        }

        DeviceRepository repository = new DeviceRepository(lookupDataSource());
        List<DeviceRow> devices;
        try {
            devices = repository.listDevices();
        } catch (SQLException e) {
            throw new IllegalStateException("Não foi possível ler simut_devices pelo pool jdbc/simut ("
                + e.getMessage() + "). Confira se o driver do PostgreSQL está no lib do CATALINA_BASE (sem ele, "
                + "\"Cannot load JDBC driver class\"), se o PostgreSQL está no ar, se o schema.sql foi aplicado, se "
                + "SIMUT_DB_URL, SIMUT_DB_USER e SIMUT_DB_PASSWORD estão certos e se o Tomcat tem "
                + "-Dorg.apache.tomcat.util.digester.PROPERTY_SOURCE=org.apache.tomcat.util.digester."
                + "EnvironmentPropertySource (sem ele o context.xml fica com o texto ${SIMUT_DB_URL}).", e);
        }

        // Virtual threads: every wait here is blocking I/O against a slow microcontroller that answers one request at
        // a time, which is the case they exist for. The registry does not own an executor it is given, so this
        // listener is the one that shuts it down.
        executor = Executors.newVirtualThreadPerTaskExecutor();
        registry = new SimutClientRegistry(executor);
        try {
            // The webhook is unauthenticated: without a cooldown, anyone who can reach it and forges X-SIMUT-Cfg makes
            // the server log in to the device and read it five times per POST. Inside the window the call answers
            // false and touches nothing.
            registry.setSyncCooldown(Duration.ofSeconds(5));
            String user = env("SIMUT_SERVICE_USER");
            String password = env("SIMUT_SERVICE_PASSWORD");
            int registered = 0;
            for (DeviceRow device : devices) {
                try {
                    registry.register(device.uid(), device.useHttps()
                        ? SimutConfig.https(device.host(), device.port(), user, password)
                        : SimutConfig.http(device.host(), device.port(), user, password));
                    registered++;
                } catch (IllegalArgumentException e) {
                    // One bad row must not take the whole fleet down with it.
                    LOG.log(Level.ERROR, "Aparelho " + Http.safe(device.uid()) + " ignorado: host ou porta inválidos "
                        + "em simut_devices (" + e.getMessage() + "). Corrija a linha e reinicie o Tomcat.");
                }
            }
            ServletContext context = event.getServletContext();
            context.setAttribute(ATTR_REGISTRY, registry);
            context.setAttribute(ATTR_REPOSITORY, repository);
            LOG.log(Level.INFO, "SIMUT backend pronto: " + registered + " de " + devices.size()
                + " aparelho(s) registrado(s)");
        } catch (RuntimeException e) {
            release();
            throw e;
        }
    }

    @Override
    public void contextDestroyed(ServletContextEvent event) {
        ServletContext context = event.getServletContext();
        context.removeAttribute(ATTR_REGISTRY);
        context.removeAttribute(ATTR_REPOSITORY);
        release();
    }

    /**
     * Idempotent, and safe when {@code contextInitialized} failed half way (Tomcat still calls
     * {@code contextDestroyed} on a context that failed to start).
     */
    private void release() {
        SimutClientRegistry closing = registry;
        ExecutorService pool = executor;
        registry = null;
        executor = null;
        if (closing == null) {
            return;
        }
        try {
            // Logs out of every device, which frees its session slots (a device accepts three in total).
            closing.close();
        } catch (RuntimeException e) {
            LOG.log(Level.WARNING, "Falha ao fechar o registry: " + Http.describe(e));
        }
        // The registry closes the HttpClient it created (on Java 21 that ends its selector thread, which would
        // otherwise outlive the undeploy), but not an executor it was given: that one is ours to shut down.
        stopExecutor(pool);
    }

    private static void stopExecutor(ExecutorService pool) {
        pool.shutdown();
        try {
            if (!pool.awaitTermination(5, TimeUnit.SECONDS)) {
                pool.shutdownNow();
                pool.awaitTermination(5, TimeUnit.SECONDS);
            }
        } catch (InterruptedException e) {
            pool.shutdownNow();
            Thread.currentThread().interrupt();
        }
    }

    private static DataSource lookupDataSource() {
        try {
            InitialContext initial = new InitialContext();
            try {
                return (DataSource) initial.lookup("java:comp/env/jdbc/simut");
            } finally {
                initial.close();
            }
        } catch (NamingException e) {
            throw new IllegalStateException("O recurso JNDI jdbc/simut não existe. Confira se o WAR leva "
                + "META-INF/context.xml e se o driver do PostgreSQL está em $CATALINA_BASE/lib.", e);
        }
    }

    /** A setting of the Tomcat process's environment; {@code null} when it is missing or blank. Also read by {@link ApiAccessFilter}. */
    static String env(String name) {
        String value = System.getenv(name);
        return value == null || value.isBlank() ? null : value;
    }
}
