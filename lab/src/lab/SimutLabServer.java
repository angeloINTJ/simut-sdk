package lab;

import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.angelointj.simut.SimutClient;
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.SimutException;
import io.github.angelointj.simut.SimutException.SimutApiException;
import io.github.angelointj.simut.SimutException.SimutAuthException;
import io.github.angelointj.simut.SimutException.SimutBusyException;
import io.github.angelointj.simut.SimutException.SimutPasswordChangeRequiredException;
import io.github.angelointj.simut.SimutException.SimutRejectedException;
import io.github.angelointj.simut.SimutPermissions;
import io.github.angelointj.simut.model.AlarmLimitsUpdate;
import io.github.angelointj.simut.model.ChannelLimit;
import io.github.angelointj.simut.model.CommitResult.IssuedCredential;
import io.github.angelointj.simut.model.CreatedUser;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.DeviceStatus.LiveReading;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.SimutConfig;
import io.github.angelointj.simut.model.SimutSensor;
import io.github.angelointj.simut.model.SimutUser;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.AccessDeniedException;
import java.nio.file.FileSystemException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.Consumer;
import java.util.function.Supplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Servidor backend didático do laboratório local do {@code simut-sdk}.
 *
 * <p>Em produção, este papel é desempenhado pela sua aplicação Java 21 rodando no
 * Apache Tomcat 11, inicializando um único {@link SimutClientRegistry} no
 * {@code ServletContextListener} com {@code Executors.newVirtualThreadPerTaskExecutor()}
 * e persistindo os snapshots no PostgreSQL. Aqui usamos apenas a biblioteca padrão do
 * JDK ({@link HttpServer}) e um arquivo JSON local ({@code lab/build/db_state.json})
 * para que você possa ver tudo funcionando sem precisar instalar Tomcat nem PostgreSQL.
 */
public final class SimutLabServer {

    private static final int MAX_TRACE_ENTRIES = 80;
    /** Quantos webhooks a lista (e o db_state.json) guarda: os mais novos; ao passar disso o mais antigo sai. */
    private static final int MAX_WEBHOOK_EVENTS = 50;
    /**
     * Quanto de cada webhook fica guardado (bytes UTF-8 do JSON compacto). O corpo aceito chega a 64 KiB e a lista tem
     * {@value #MAX_WEBHOOK_EVENTS} eventos: guardar o corpo inteiro (e regravá-lo a cada POST) dava um db_state.json de
     * 17,6 MB e um overview de 6,4 MB com 60 webhooks de 64 KiB (medido em 2026-12-09). Um evento real do firmware tem
     * algumas centenas de bytes e cabe inteiro; só o que passa disso vira prévia.
     */
    static final int WEBHOOK_PREVIEW_BYTES = 512;
    /**
     * O cabeçalho {@code X-SIMUT-Cfg} é de quem envia o webhook, e um CRC tem 8 caracteres: nos registros e no trace
     * guarda-se só o começo, para um cabeçalho enorme não inflar a lista de eventos pelo outro lado.
     */
    private static final int CFG_DISPLAY_BYTES = 64;
    /** Corpo máximo aceito em qualquer rota (evita esgotar memória com {@code readAllBytes}). */
    private static final int MAX_REQUEST_BODY_BYTES = 65536;

    /**
     * Threads que atendem pedidos HTTP. Com {@code newCachedThreadPool()} cada conexão com pedido incompleto prendia
     * uma thread nova e para sempre, sem teto (a medição datada está em docs/VERIFICATION.md). O painel e os testes
     * nunca passam de uns 12 pedidos simultâneos; o que passar do limite espera na fila do pool. O teto tem um custo:
     * este número de conexões paradas ocupa o pool inteiro até o {@code maxReqTime} (10 s) fechá-las, e nesse intervalo
     * o lab não atende.
     */
    static final int HTTP_MAX_THREADS = 32;
    /** Ociosidade (s) depois da qual o pool devolve uma thread parada: o pool volta a ter só as que estão em uso. */
    private static final long HTTP_THREAD_KEEPALIVE_SEC = 30L;

    /**
     * Prazos do {@code HttpServer} do JDK, em segundos, como propriedades {@code sun.net.httpserver.*}. O JDK lê as
     * três UMA vez, ao carregar a classe de configuração, no primeiro servidor criado no processo: por isso
     * {@link #configureHttpDeadlines()} roda antes de {@code HttpServer.create}. Sem elas o JDK espera para sempre
     * (-1) por um pedido que nunca termina de chegar. Uma propriedade que o operador já definiu com {@code -D} vale.
     * <ul>
     *   <li>{@code maxReqTime}: do aceite da conexão até a linha de requisição e os cabeçalhos estarem completos.
     *       No loopback isso leva milissegundos; 10 s cobre um cliente travado por um instante e fecha o resto.</li>
     *   <li>{@code maxRspTime}: dos cabeçalhos completos até a resposta enviada, o que inclui ler o corpo. Fica acima
     *       do pior pedido legítimo (um {@code touch-test} leva uns 10 s; a espera de reinício do SDK, mais).</li>
     *   <li>{@code idleInterval}: conexão ociosa entre dois pedidos (keep-alive); é o padrão do JDK, escrito aqui
     *       para o laboratório não depender de ele mudar.</li>
     * </ul>
     */
    static final String[][] HTTP_DEADLINES = {
        {"sun.net.httpserver.maxReqTime", "10"},
        {"sun.net.httpserver.maxRspTime", "120"},
        {"sun.net.httpserver.idleInterval", "30"},
    };
    /** Cabeçalho exigido nas rotas mutáveis: navegadores não o enviam em formulários/requests cross-site simples. */
    private static final String CSRF_HEADER = "X-Requested-With";
    private static final String CSRF_HEADER_VALUE = "SimutLab";

    /**
     * Profundidade máxima de arrays/objetos aninhados que o {@link LabJson} aceita. O parser é recursivo: sem
     * limite, {@code [} x 32000 cabe nos 64 KiB do corpo e estoura a pilha da thread do servidor. Os JSON
     * reais (corpos do painel, eventos do firmware) têm no máximo 3 níveis.
     */
    static final int MAX_JSON_DEPTH = 64;

    /**
     * Intervalo mínimo entre duas sincronizações completas disparadas por webhook para o mesmo aparelho,
     * contado a partir do FIM da anterior. O webhook não é autenticado: sem cooldown, qualquer processo local
     * que forje {@code X-SIMUT-Cfg} faz o lab refazer 4 leituras no aparelho (que atende uma requisição por
     * vez) a cada POST. 1 s limita um laço de POSTs forjados a cerca de 1 sync por segundo e ainda não
     * atrapalha o painel: a equalização do experimento "edição na tela física" leva algumas centenas de ms
     * e, se um segundo clique chegar antes de 1 s, a resposta diz {@code crcChanged=false} e o trace aponta o
     * cooldown como causa, em vez de fingir uma equalização que não houve. O webhook suprimido é descartado, não
     * reenfileirado: o banco só equaliza no próximo webhook com CRC diferente que chegar depois da janela.
     */
    private static final Duration WEBHOOK_SYNC_COOLDOWN = Duration.ofSeconds(1);

    /**
     * O aparelho responde {@code 503 Display in use} com {@code Retry-After: 5} e o SDK dorme esse tempo antes
     * de repetir. Uma chamada que terminou em menos que isto não passou por um 503, mesmo com o toque ativo.
     */
    private static final long BUSY_RETRY_MIN_MS = 4000L;

    /** Espera do experimento "edição na tela física" pelo webhook + sync: {@value} consultas de 100 ms. */
    private static final int PANEL_EDIT_POLLS = 15;
    private static final long PANEL_EDIT_POLL_MS = 100L;

    /** CSP das respostas que não são a página: nada carrega nem é embutido a partir de uma resposta de API. */
    private static final String CSP_API =
        "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

    private static final Pattern SCRIPT_ELEMENT =
        Pattern.compile("<script\\b([^>]*)>(.*?)</script\\s*>", Pattern.CASE_INSENSITIVE | Pattern.DOTALL);
    private static final Pattern STYLE_ELEMENT =
        Pattern.compile("<style\\b[^>]*>(.*?)</style\\s*>", Pattern.CASE_INSENSITIVE | Pattern.DOTALL);
    private static final Pattern SRC_ATTRIBUTE = Pattern.compile("\\bsrc\\s*=", Pattern.CASE_INSENSITIVE);
    /** Atributo {@code onclick=} e afins, tanto no HTML quanto em marcação montada dentro do JavaScript. */
    private static final Pattern INLINE_HANDLER =
        Pattern.compile("<[a-z][^>]*\\son[a-z]+\\s*=", Pattern.CASE_INSENSITIVE | Pattern.DOTALL);
    /**
     * Atributo {@code style=} (no HTML ou em marcação montada em JavaScript) e as duas formas de JavaScript que a CSP
     * de estilo também bloqueia: {@code setAttribute("style", ...)} e {@code .cssText}. Já {@code el.style.cor = ...}
     * é sempre permitido e não conta.
     */
    private static final Pattern INLINE_STYLE_ATTRIBUTE = Pattern.compile(
        "<[a-z][^>]*\\sstyle\\s*=|setAttribute\\(\\s*[\"']style[\"']|\\.cssText\\b",
        Pattern.CASE_INSENSITIVE | Pattern.DOTALL);

    private static final class PayloadTooLargeException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        PayloadTooLargeException(String message) {
            super(message);
        }
    }

    /** Reset ou exclusão da conta que o próprio lab usa: o lab perderia o acesso ao aparelho. */
    private static final class ServiceAccountProtectedException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        ServiceAccountProtectedException(String message) {
            super(message);
        }
    }
    /** O pedido é válido, mas o estado do aparelho não permite o que ele pede (409). */
    private static final class DeviceStateConflictException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        DeviceStateConflictException(String message) {
            super(message);
        }
    }

    /**
     * O {@code db_state.json} não pôde ser gravado: o estado novo só existe na memória do lab. A mensagem já diz o que houve e o
     * que fazer, então vai inteira para a resposta (500) e para o trace.
     */
    private static final class DbStateWriteException extends RuntimeException {
        private static final long serialVersionUID = 1L;
        /** Só o motivo ("o laboratório não tem permissão de escrita em /pasta"): as rotas que emitem senha compõem a própria mensagem com ele. */
        private final String reason;

        DbStateWriteException(String message, String reason, Throwable cause) {
            super(message, cause);
            this.reason = reason;
        }

        String reason() {
            return reason;
        }
    }

    /**
     * A conexão caiu (o cliente foi embora, ou o prazo do JDK a fechou) com o corpo do pedido pela metade. Não é defeito do lab:
     * vira uma linha no log, e não a pilha de uma exceção por conexão.
     */
    private static final class RequestBodyInterruptedException extends IOException {
        private static final long serialVersionUID = 1L;

        RequestBodyInterruptedException(String message, IOException cause) {
            super(message, cause);
        }
    }

    private static final DateTimeFormatter TIME_FMT =
        DateTimeFormatter.ofPattern("HH:mm:ss.SSS").withZone(ZoneId.systemDefault());

    private record DeviceTarget(String uid, String label, String host, int port) {
        String baseUrl() {
            return "http://" + host + ":" + port;
        }
    }

    private final int port;
    /** Conta que o lab usa para falar com os aparelhos: reset e exclusão dela são recusados (409). */
    private final String serviceUser;
    private final Path dataDir;
    private final Path webDir;
    private final Path dbFile;
    private final List<DeviceTarget> targets;
    private final SimutClientRegistry registry;
    private final HttpClient simControlHttp;

    private final Object stateLock = new Object();
    /** Sobe a cada mudança do que o db_state.json mostra (snapshot ou evento). Protegido por stateLock. */
    private long stateVersion;
    /**
     * Trava só do ARQUIVO db_state.json. A gravação (I/O) acontece com ela e SEM o stateLock: antes, cada webhook
     * regravava o arquivo inteiro com o stateLock na mão, e todo o resto (trace, overview, snapshots) esperava o disco.
     * Ordem das travas: dbFileLock primeiro, stateLock por dentro, nunca o contrário.
     */
    private final Object dbFileLock = new Object();
    /** Versão do estado que o arquivo mostra agora. Protegido por dbFileLock. */
    private long writtenVersion;
    /** Quantas vezes o arquivo foi de fato gravado (a sonda confere que um estado já gravado não é gravado de novo). */
    private long dbWrites;
    private final Map<String, DeviceSnapshot> latestSnapshots = new LinkedHashMap<>();
    private final Map<String, String> lastSyncAtByUid = new LinkedHashMap<>();
    /** Carimbo de ordem (nanoTime, antes da leitura) do snapshot que está gravado, por aparelho. Protegido por stateLock. */
    private final Map<String, Long> snapshotFetchedAtNanos = new LinkedHashMap<>();
    private final List<Map<String, Object>> webhookEvents = new ArrayList<>();
    private final Deque<Map<String, Object>> traceLog = new ArrayDeque<>();
    /**
     * Uma trava por aparelho: "alterar -> ler o snapshot -> gravar" é uma seção só. Sem ela, dois pedidos
     * concorrentes leem em ordens diferentes das que gravam e o snapshot antigo pode ser o último a ser gravado.
     */
    private final Map<String, ReentrantLock> deviceLocks = new ConcurrentHashMap<>();

    private volatile HttpServer httpServer;
    private volatile ExecutorService httpExecutor;

    public SimutLabServer(
        int port, int sim1Port, int sim2Port, String serviceUser, String servicePassword, Path dataDir, Path webDir
    ) {
        this.port = port;
        this.serviceUser = serviceUser;
        this.dataDir = dataDir;
        this.webDir = webDir;
        this.dbFile = dataDir.resolve("db_state.json");

        // No Tomcat 11 com Java 21, recomenda-se:
        // new SimutClientRegistry(Executors.newVirtualThreadPerTaskExecutor())
        this.registry = new SimutClientRegistry();
        this.registry.setSyncCooldown(WEBHOOK_SYNC_COOLDOWN);
        this.simControlHttp = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(5))
            .build();

        this.targets = List.of(
            new DeviceTarget("SIMU000000000001", "Câmara Fria 01", "127.0.0.1", sim1Port),
            new DeviceTarget("SIMU000000000002", "Sala Vacinas 02", "127.0.0.1", sim2Port)
        );

        for (DeviceTarget t : targets) {
            // Cada aparelho ganha um SimutClient gerenciado pelo Registry (1 sessão reutilizada,
            // com ReentrantLock interno para serializar requisições concorrentes).
            SimutConfig cfg = SimutConfig.http(t.host(), t.port(), serviceUser, servicePassword);
            registry.register(t.uid(), cfg);
        }
    }

    public static void main(String[] args) throws Exception {
        int port;
        int sim1Port;
        int sim2Port;
        try {
            port = envPort("LAB_PORT", 8090);
            sim1Port = envPort("SIM1_PORT", 18081);
            sim2Port = envPort("SIM2_PORT", 18082);
            if (port == sim1Port || port == sim2Port || sim1Port == sim2Port) {
                throw new IllegalArgumentException("LAB_PORT, SIM1_PORT e SIM2_PORT precisam ser diferentes ("
                    + port + ", " + sim1Port + ", " + sim2Port + ")");
            }
        } catch (IllegalArgumentException e) {
            System.err.println("[SimutLabServer] Configuração inválida: " + e.getMessage());
            System.exit(2);
            return;
        }
        String serviceUser = envOrDefault("SIMUT_SERVICE_USER", "servidor");
        String servicePass = envOrDefault("SIMUT_SERVICE_PASSWORD", "servidor1234");
        Path dataDir = Path.of(envOrDefault("LAB_DATA_DIR", "lab/build"));
        Path webDir = Path.of(envOrDefault("LAB_WEB_DIR", "lab/web"));

        Files.createDirectories(dataDir);

        SimutLabServer server = new SimutLabServer(port, sim1Port, sim2Port, serviceUser, servicePass, dataDir, webDir);
        try {
            server.start();
        } catch (IOException e) {
            System.err.println("[SimutLabServer] Não consegui abrir 127.0.0.1:" + port + ": " + e.getMessage());
            System.exit(1);
        }
    }

    private static String envOrDefault(String name, String fallback) {
        String v = System.getenv(name);
        return (v == null || v.isBlank()) ? fallback : v.trim();
    }

    private static int envPort(String name, int fallback) {
        String raw = envOrDefault(name, String.valueOf(fallback));
        try {
            int p = Integer.parseInt(raw);
            if (p >= 1 && p <= 65535) {
                return p;
            }
        } catch (NumberFormatException ignored) {
            // cai na mensagem abaixo
        }
        throw new IllegalArgumentException(name + " inválida: '" + raw + "' (use um número de 1 a 65535)");
    }

    public void start() throws IOException {
        // A porta é aberta ANTES da sincronização inicial, que pode levar segundos com um aparelho fora do ar:
        // se a porta estiver ocupada, o lab falha na hora (e o start_lab.sh enxerga o PID morto) em vez de
        // descobrir só depois. Conexões que chegarem durante a sync ficam na fila e são atendidas no start().
        configureHttpDeadlines();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
        ExecutorService pool = newHttpPool();
        server.setExecutor(pool);
        server.createContext("/", this::handleHttp);
        this.httpServer = server;
        this.httpExecutor = pool;

        // Garante logout limpo (GET /logout) em todos os aparelhos quando o servidor encerrar,
        // exatamente como o ServletContextListener.contextDestroyed() faz no Tomcat 11.
        Runtime.getRuntime().addShutdownHook(new Thread(this::shutdown, "simut-lab-shutdown"));

        syncAllAtStartup();
        server.start();

        System.out.println("[SimutLabServer] Rodando em http://127.0.0.1:" + port
            + " (simuladores em " + targets.get(0).port() + " e " + targets.get(1).port()
            + "; conta de serviço: " + serviceUser + ")");
    }

    /**
     * Define os prazos de {@link #HTTP_DEADLINES} que o operador ainda não definiu. Precisa rodar antes do primeiro
     * {@code HttpServer.create} do processo (ver o comentário da constante).
     */
    static void configureHttpDeadlines() {
        for (String[] deadline : HTTP_DEADLINES) {
            if (System.getProperty(deadline[0]) == null) {
                System.setProperty(deadline[0], deadline[1]);
            }
        }
    }

    /** Pool limitado: no máximo {@link #HTTP_MAX_THREADS} threads, e a fila não cria thread nenhuma. */
    static ThreadPoolExecutor newHttpPool() {
        AtomicInteger counter = new AtomicInteger();
        ThreadFactory names = task -> new Thread(task, "simut-lab-http-" + counter.incrementAndGet());
        ThreadPoolExecutor pool = new ThreadPoolExecutor(
            HTTP_MAX_THREADS, HTTP_MAX_THREADS, HTTP_THREAD_KEEPALIVE_SEC, TimeUnit.SECONDS,
            new LinkedBlockingQueue<>(), names);
        pool.allowCoreThreadTimeOut(true);
        return pool;
    }

    /**
     * Primeiro para de aceitar requisições, depois fecha o registry. Na ordem inversa, um pedido que chegasse
     * no meio do desligamento encontraria clientes já fechados (ou, pior, abriria uma sessão nova no aparelho
     * depois do logout, que ninguém mais encerraria).
     */
    private void shutdown() {
        System.out.println("[SimutLabServer] Encerrando: parando o servidor HTTP...");
        HttpServer server = httpServer;
        if (server != null) {
            server.stop(1);
        }
        ExecutorService pool = httpExecutor;
        if (pool != null) {
            pool.shutdown();
        }
        System.out.println("[SimutLabServer] Liberando sessões no SimutClientRegistry...");
        registry.close();
    }

    private void syncAllAtStartup() {
        for (DeviceTarget t : targets) {
            boolean ok = false;
            for (int attempt = 1; attempt <= 15; attempt++) {
                try {
                    long t0 = System.nanoTime();
                    DeviceSnapshot snap = registry.get(t.uid()).fetchSnapshot();
                    long ms = elapsedMs(t0);
                    persistSnapshot(t.uid(), snap, "Sincronização inicial no startup", t0);
                    addTrace("SDK -> SIMUT", "fetchSnapshot(" + t.uid() + ")", ms,
                        "Carga inicial concluída (cfg=" + snap.status().cfgCrc() + ")", true);
                    ok = true;
                    break;
                } catch (DbStateWriteException ex) {
                    // O aparelho respondeu e o snapshot já está na memória: ler de novo não conserta a gravação (e repetiria a
                    // falha 15 vezes). O motivo já foi para o stderr; o trace diz que a carga não chegou ao arquivo.
                    addTrace("SDK -> SIMUT", "fetchSnapshot(" + t.uid() + ")", 0,
                        "Aparelho lido, mas a carga inicial não chegou ao arquivo. " + ex.getMessage(), false);
                    ok = true;
                    break;
                } catch (RuntimeException ex) {
                    if (attempt == 15) {
                        addTrace("SDK -> SIMUT", "fetchSnapshot(" + t.uid() + ")", 0,
                            "Falha no startup: " + ex.getMessage(), false);
                    } else {
                        sleepMs(300);
                    }
                }
            }
            if (!ok) {
                System.err.println("[SimutLabServer] Aviso: não foi possível sincronizar " + t.uid() + " no startup.");
            }
        }
    }

    /**
     * Ponto de entrada de toda requisição. Nenhum {@link Throwable} sai daqui sem resposta HTTP: um
     * {@code Error} (pilha estourada, falta de memória) que escapasse deixaria a conexão pendurada até o
     * cliente desistir, e o JDK só registraria o erro no log.
     */
    private void handleHttp(HttpExchange ex) {
        try {
            route(ex);
        } catch (Throwable t) {
            respondToUnexpected(ex, t);
        } finally {
            ex.close();
        }
    }

    private void respondToUnexpected(HttpExchange ex, Throwable t) {
        logUnexpected(t);
        try {
            if (ex.getResponseCode() == -1) {
                String message = (t instanceof Exception && t.getMessage() != null)
                    ? t.getMessage()
                    : "Erro interno no servidor";
                sendJsonError(ex, 500, t.getClass().getSimpleName(), message);
            }
        } catch (Throwable ignored) {
            // O cliente já foi embora ou não há memória para montar a resposta: o finally de handleHttp fecha a troca.
        }
    }

    private static void logUnexpected(Throwable t) {
        if (t instanceof RequestBodyInterruptedException) {
            // Uma linha, sem pilha: 64 conexões abandonadas com a pilha de cada uma deixaram 128 linhas "at ..." e 168 KB no log.
            System.err.println("[SimutLabServer] " + t.getMessage());
            return;
        }
        if (t instanceof Exception) {
            t.printStackTrace();
            return;
        }
        // Um StackOverflowError carrega 1024 quadros: imprimi-los todos só encheria o log. Os primeiros bastam.
        System.err.println("[SimutLabServer] Erro inesperado: " + t);
        StackTraceElement[] frames = t.getStackTrace();
        for (int i = 0; i < Math.min(frames.length, 12); i++) {
            System.err.println("\tat " + frames[i]);
        }
        if (frames.length > 12) {
            System.err.println("\t... (" + (frames.length - 12) + " quadros omitidos)");
        }
    }

    private void route(HttpExchange ex) throws IOException {
        String method = ex.getRequestMethod();
        String path = ex.getRequestURI().getPath();
        if (path == null) {
            path = "";
        }
        long reqStart = System.nanoTime();

        try {
            // Defesa contra DNS rebinding: um site malicioso que resolva para 127.0.0.1 envia Host: evil.com.
            if (!isAllowedHost(ex.getRequestHeaders().getFirst("Host"))) {
                sendJsonError(ex, 403, "ForbiddenHost", "Cabeçalho Host não permitido");
                return;
            }
            if ("OPTIONS".equalsIgnoreCase(method)) {
                sendText(ex, 204, "text/plain; charset=utf-8", "");
                return;
            }
            if (path.startsWith("/api/lab/") && ("POST".equals(method) || "DELETE".equals(method))) {
                String csrfError = checkMutatingRequest(ex);
                if (csrfError != null) {
                    int code = "UnsupportedMediaType".equals(csrfError) ? 415 : 403;
                    sendJsonError(ex, code, csrfError, "Requisição bloqueada pela proteção CSRF do laboratório");
                    return;
                }
            }

            // HEAD só nas duas rotas baratas e somente leitura; o corpo é omitido em sendBytes.
            boolean readOnly = "GET".equals(method) || "HEAD".equals(method);
            if (readOnly && "/".equals(path)) {
                serveIndexHtml(ex);
                return;
            }
            if (readOnly && "/api/lab/health".equals(path)) {
                Map<String, Object> health = new LinkedHashMap<>();
                health.put("ok", true);
                health.put("port", port);
                health.put("devices", targets.size());
                sendJson(ex, 200, health);
                return;
            }
            if ("GET".equals(method) && "/api/lab/overview".equals(path)) {
                sendJson(ex, 200, buildOverviewPayload());
                return;
            }
            if ("POST".equals(method) && "/webhook/simut".equals(path)) {
                handleWebhook(ex, reqStart);
                return;
            }

            if (path.startsWith("/api/lab/devices/")) {
                handleDeviceRoute(ex, method, path, reqStart);
                return;
            }

            sendJsonError(ex, 404, "NotFound", "Rota não encontrada: " + method + " " + path);
        } catch (SimutAuthException authEx) {
            int code = authEx.getLockSec() > 0 ? 423 : 401;
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), authEx.getMessage(), false);
            sendJsonError(ex, code, "SimutAuthException", authEx.getMessage());
        } catch (SimutPasswordChangeRequiredException pwEx) {
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), pwEx.getMessage(), false);
            sendJsonError(ex, 409, "SimutPasswordChangeRequiredException", pwEx.getMessage());
        } catch (SimutRejectedException rejEx) {
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), rejEx.getMessage(), false);
            Map<String, Object> err = new LinkedHashMap<>();
            err.put("error", rejEx.getMessage());
            err.put("type", "SimutRejectedException");
            err.put("rejected", rejEx.getRejectedFields());
            sendJson(ex, 422, err);
        } catch (SimutBusyException busyEx) {
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), busyEx.getMessage(), false);
            ex.getResponseHeaders().set("Retry-After", String.valueOf(busyEx.getRetryAfterSec()));
            sendJsonError(ex, 503, "SimutBusyException", busyEx.getMessage());
        } catch (SimutApiException apiEx) {
            int code = (apiEx.getStatusCode() >= 400 && apiEx.getStatusCode() < 500) ? apiEx.getStatusCode() : 502;
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), apiEx.getMessage(), false);
            sendJsonError(ex, code, "SimutApiException", apiEx.getMessage());
        } catch (SimutException simutEx) {
            addTrace("SDK -> SIMUT", path, elapsedMs(reqStart), simutEx.getMessage(), false);
            sendJsonError(ex, 502, "SimutException", simutEx.getMessage());
        } catch (ServiceAccountProtectedException protectedEx) {
            addTrace("Lab -> Proteção", path, elapsedMs(reqStart), protectedEx.getMessage(), false);
            sendJsonError(ex, 409, "ServiceAccountProtected", protectedEx.getMessage());
        } catch (DeviceStateConflictException conflictEx) {
            addTrace("Lab -> Aparelho", path, elapsedMs(reqStart), conflictEx.getMessage(), false);
            sendJsonError(ex, 409, "DeviceStateConflict", conflictEx.getMessage());
        } catch (DbStateWriteException dbEx) {
            // O pedido chegou, mas o "banco" não foi gravado: dizer 200 prometeria um arquivo que não tem a mudança.
            addTrace("Backend -> Banco", path, elapsedMs(reqStart), dbEx.getMessage(), false);
            sendJsonError(ex, 500, "DbStateWriteFailed", dbEx.getMessage());
        } catch (PayloadTooLargeException tooLarge) {
            sendJsonError(ex, 413, "PayloadTooLarge", tooLarge.getMessage());
        } catch (IllegalArgumentException argEx) {
            sendJsonError(ex, 400, "IllegalArgumentException", argEx.getMessage());
        }
        // Qualquer outra exceção, ou Error, sobe para handleHttp, que responde 500 e fecha a troca.
    }

    private void handleDeviceRoute(HttpExchange ex, String method, String path, long reqStart) throws IOException {
        String rest = path.substring("/api/lab/devices/".length());
        String[] parts = rest.split("/");
        if (parts.length < 2) {
            sendJsonError(ex, 404, "NotFound", "Rota de aparelho inválida");
            return;
        }
        // Sem decodificar de novo: getPath() já entregou o caminho decodificado, e uma segunda decodificação fazia
        // "%2531" (o texto "%31") valer "1" e o URLDecoder ainda trocava "+" por espaço.
        String uid = parts[0];
        DeviceTarget target = findTarget(uid);
        if (target == null) {
            sendJsonError(ex, 404, "NotFound", "Aparelho desconhecido: " + uid);
            return;
        }
        // Rota e método são conferidos ANTES de pegar a trava do aparelho: um GET que nem existe esperava por um
        // touch-test inteiro (4,5 s, medido na revisão de 2026-12-09) para só então responder 404.
        DeviceRoute route = matchDeviceRoute(method, parts);
        if (route == null) {
            sendJsonError(ex, 404, "NotFound", "Rota de aparelho não encontrada: " + method + " " + path);
            return;
        }
        SimutClient client = registry.get(uid);

        // O corpo é lido ANTES de pegar a trava do aparelho: um cliente lento, ou um corpo grande demais ou
        // inválido, não pode segurar o aparelho para os outros pedidos.
        String body = "POST".equals(method) ? readRequestBody(ex) : "";

        // O panel-edit não pega a trava: ele espera o webhook que o próprio simulador dispara, e a sync
        // disparada pelo webhook grava o snapshot sem passar por aqui.
        if (route == DeviceRoute.PANEL_EDIT) {
            handlePanelEdit(ex, uid, target, body, reqStart);
            return;
        }

        ReentrantLock gate = deviceLocks.computeIfAbsent(uid, k -> new ReentrantLock(true));
        gate.lock();
        try {
            handleLockedDeviceRoute(ex, route, parts, uid, target, client, body, reqStart);
        } finally {
            gate.unlock();
        }
    }

    /** As rotas de {@code /api/lab/devices/{uid}/...}: a única tabela de método + forma do caminho. */
    enum DeviceRoute { SYNC, RENAME, ALARMS, CREATE_USER, USER_PIN, USER_RESET, USER_DELETE, TOUCH_TEST, SIM_RESET, PANEL_EDIT }

    /**
     * A rota para o método e o caminho (já sem o prefixo, separado por {@code /}: {@code parts[0]} é o uid), ou
     * {@code null} se não existe. Não toca em aparelho nem em trava.
     */
    static DeviceRoute matchDeviceRoute(String method, String[] parts) {
        boolean post = "POST".equals(method);
        if (post && parts.length == 2 && "sync".equals(parts[1])) {
            return DeviceRoute.SYNC;
        }
        if (post && parts.length == 4 && "sensors".equals(parts[1]) && "rename".equals(parts[3])) {
            return DeviceRoute.RENAME;
        }
        if (post && parts.length == 4 && "sensors".equals(parts[1]) && "alarms".equals(parts[3])) {
            return DeviceRoute.ALARMS;
        }
        if (post && parts.length == 2 && "users".equals(parts[1])) {
            return DeviceRoute.CREATE_USER;
        }
        if (post && parts.length == 4 && "users".equals(parts[1]) && "pin".equals(parts[3])) {
            return DeviceRoute.USER_PIN;
        }
        if (post && parts.length == 4 && "users".equals(parts[1]) && "reset".equals(parts[3])) {
            return DeviceRoute.USER_RESET;
        }
        if ("DELETE".equals(method) && parts.length == 3 && "users".equals(parts[1])) {
            return DeviceRoute.USER_DELETE;
        }
        if (post && parts.length == 3 && "sim".equals(parts[1])) {
            return switch (parts[2]) {
                case "touch-test" -> DeviceRoute.TOUCH_TEST;
                case "reset" -> DeviceRoute.SIM_RESET;
                case "panel-edit" -> DeviceRoute.PANEL_EDIT;
                default -> null;
            };
        }
        return null;
    }

    private void handleLockedDeviceRoute(
        HttpExchange ex, DeviceRoute route, String[] parts, String uid, DeviceTarget target,
        SimutClient client, String body, long reqStart
    ) throws IOException {
        // POST /api/lab/devices/{uid}/sync
        if (route == DeviceRoute.SYNC) {
            DeviceSnapshot snap = fetchAndPersist(uid, client, "Sincronização manual via botão");
            addTrace("SDK -> SIMUT", "client.fetchSnapshot()", elapsedMs(reqStart),
                uid + " atualizado (cfg=" + snap.status().cfgCrc() + ")", true);
            sendJson(ex, 200, Map.of("ok", true, "cfgCrc", snap.status().cfgCrc()));
            return;
        }

        // POST /api/lab/devices/{uid}/sensors/{slot}/rename
        if (route == DeviceRoute.RENAME) {
            int slot = parseIntParam(parts[2], "slot");
            Map<String, Object> json = parseJsonObject(body);
            String name = requireString(json, "name");
            // O aparelho pula um slot vazio e responde 200; sem esta leitura o lab diria "Renomeado ao vivo".
            requireActiveSensor(client.listSensors(), slot);
            client.renameSensorsLive(Map.of(slot, name));
            addTrace("SDK -> SIMUT", "client.renameSensorsLive(" + slot + ", \"" + name + "\")",
                elapsedMs(reqStart), "Renomeado ao vivo via /api/calib sem reboot", true);
            DeviceSnapshot snap = fetchAndPersist(uid, client, "Após renameSensorsLive no slot " + slot);
            sendJson(ex, 200, Map.of("ok", true, "cfgCrc", snap.status().cfgCrc()));
            return;
        }

        // POST /api/lab/devices/{uid}/sensors/{slot}/alarms
        if (route == DeviceRoute.ALARMS) {
            AlarmRequest alarm = parseAlarmRequest(parts[2], parseJsonObject(body));
            // O aparelho ignora em silêncio (200) um slot sem sensor ativo: sem esta leitura o lab diria "atualizado".
            requireActiveSensor(client.listSensors(), alarm.slot());
            AlarmLimitsUpdate.Builder b = AlarmLimitsUpdate.forSlot(alarm.slot());
            if (alarm.tempMin() != null) {
                b.temp(ChannelLimit.of(alarm.tempMin(), alarm.tempMax()));
            }
            if (alarm.active() != null) {
                b.active(alarm.active());
            }
            if (alarm.maintSeconds() != null) {
                b.maintSeconds(alarm.maintSeconds());
            }
            try {
                client.updateAlarms(List.of(b.build()));
            } catch (SimutApiException e) {
                throw explainAlarmRefusal(e, alarm, reqStart);
            }
            // O trace e a resposta dizem só o que este pedido mandou o aparelho aplicar, campo por campo.
            addTrace("SDK -> SIMUT", "client.updateAlarms(slot=" + alarm.slot() + ")",
                elapsedMs(reqStart), "Aplicado no slot " + alarm.slot() + ": " + alarm.describe(), true);
            DeviceSnapshot snap = fetchAndPersist(uid, client, "Após updateAlarms no slot " + alarm.slot());
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", true);
            res.put("cfgCrc", snap.status().cfgCrc());
            res.put("slot", alarm.slot());
            res.put("applied", alarm.applied());
            sendJson(ex, 200, res);
            return;
        }

        // POST /api/lab/devices/{uid}/users
        if (route == DeviceRoute.CREATE_USER) {
            Map<String, Object> json = parseJsonObject(body);
            String name = requireString(json, "name");
            int perms = json.get("perms") != null ? requireKnownPerms(json.get("perms")) : SimutPermissions.PANEL_OPERATOR_LIMITS;
            String pin = optionalPin(json);
            CreatedUser created;
            try {
                created = client.createUser(name, perms, pin);
            } catch (SimutException e) {
                throw explainPinFailure(e, uid, client);
            }
            addTrace("SDK -> SIMUT", "client.createUser(\"" + name + "\", perms=" + perms + ")",
                elapsedMs(reqStart),
                "Usuário criado; senha temporária emitida uma única vez" + (created.pinRejected() ? " (PIN rejeitado)" : ""),
                true);
            try {
                fetchAndPersist(uid, client, "Após createUser(" + name + ")");
            } catch (DbStateWriteException e) {
                String account = created.username() != null ? created.username() : name;
                throw withoutTemporaryPassword(e, "O usuário '" + truncateUtf8(account, 40) + "' foi criado no aparelho");
            }
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", true);
            res.put("username", created.username());
            res.put("temporaryPassword", created.temporaryPassword());
            res.put("pinRejected", created.pinRejected());
            sendJson(ex, 200, res);
            return;
        }

        // POST /api/lab/devices/{uid}/users/{id}/pin
        if (route == DeviceRoute.USER_PIN) {
            int userId = parseIntParam(parts[2], "userId");
            Map<String, Object> json = parseJsonObject(body);
            if (!json.containsKey("pin") || json.size() != 1) {
                throw new IllegalArgumentException("Corpo deve conter apenas a chave \"pin\" (texto; \"\" remove o PIN)");
            }
            Object rawPinObj = json.get("pin");
            if (!(rawPinObj instanceof String rawPin)) {
                throw new IllegalArgumentException("Campo \"pin\" deve ser texto (string JSON; \"\" remove o PIN)");
            }
            String trimmedPin = rawPin.trim();
            if (trimmedPin.isEmpty()) {
                client.clearUserPin(userId);
                addTrace("SDK -> SIMUT", "client.clearUserPin(" + userId + ")",
                    elapsedMs(reqStart), "PIN do painel removido", true);
            } else {
                try {
                    client.setUserPin(userId, trimmedPin);
                } catch (SimutException e) {
                    throw explainPinFailure(e, uid, client);
                }
                addTrace("SDK -> SIMUT", "client.setUserPin(" + userId + ")",
                    elapsedMs(reqStart), "PIN do painel atualizado", true);
            }
            fetchAndPersist(uid, client, "Após alteração de PIN do usuário " + userId);
            sendJson(ex, 200, Map.of("ok", true));
            return;
        }

        // POST /api/lab/devices/{uid}/users/{id}/reset
        if (route == DeviceRoute.USER_RESET) {
            int userId = parseIntParam(parts[2], "userId");
            rejectServiceAccount(client, userId, "Redefinir a senha dela");
            IssuedCredential cred = client.resetUserPassword(userId);
            addTrace("SDK -> SIMUT", "client.resetUserPassword(" + userId + ")",
                elapsedMs(reqStart), "Nova senha temporária emitida para " + cred.username(), true);
            try {
                fetchAndPersist(uid, client, "Após reset de senha do usuário " + userId);
            } catch (DbStateWriteException e) {
                throw withoutTemporaryPassword(e, "A senha de '" + truncateUtf8(cred.username(), 40) + "' foi redefinida no aparelho");
            }
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", true);
            res.put("username", cred.username());
            res.put("temporaryPassword", cred.password());
            sendJson(ex, 200, res);
            return;
        }

        // DELETE /api/lab/devices/{uid}/users/{id}
        if (route == DeviceRoute.USER_DELETE) {
            int userId = parseIntParam(parts[2], "userId");
            rejectServiceAccount(client, userId, "Excluí-la");
            client.deleteUser(userId);
            addTrace("SDK -> SIMUT", "client.deleteUser(" + userId + ")",
                elapsedMs(reqStart), "Usuário removido", true);
            fetchAndPersist(uid, client, "Após deleteUser(" + userId + ")");
            sendJson(ex, 200, Map.of("ok", true));
            return;
        }

        // POST /api/lab/devices/{uid}/sim/touch-test
        if (route == DeviceRoute.TOUCH_TEST) {
            // O teste reaplica o estado ATUAL do alarme do slot 0, então o aparelho não muda. Esse estado vem do
            // aparelho, numa leitura nova e ANTES de tocar a tela (a janela de 3 s do toque não é gasta aqui): sem
            // sensor no slot 0, ou com o aparelho fora do ar, o teste para sem ter mexido em nada. Antes, sem snapshot
            // (a sincronização inicial falhou), o lab presumia "ligado" e ligava o alarme do slot 0 como efeito colateral.
            boolean currentActive = alarmActiveOf(client.listSensors(), 0);
            HttpResponse<String> touchResp = callSimulator("POST", target.baseUrl() + "/_sim/touch?sec=3", "");
            if (touchResp.statusCode() != 200) {
                sendJsonError(ex, 502, "SimulatorError", "Falha ao simular toque no display: " + touchResp.body());
                return;
            }
            // Confirma no simulador (GET /_sim/state -> touch_active) em vez de presumir que o toque pegou.
            Boolean touchActive = readTouchActive(target);
            String touchSummary;
            if (touchActive == null) {
                touchSummary = "Toque pedido por 3 s, mas não consegui confirmar o estado (GET /_sim/state falhou)";
            } else if (touchActive) {
                touchSummary = "Tela física tocada por 3 s (touch_active=true confirmado): o aparelho responde 503 Display in use com Retry-After: 5";
            } else {
                touchSummary = "Toque pedido, mas o simulador informa touch_active=false: o aparelho não deve responder 503";
            }
            addTrace("Simulador", "POST /_sim/touch?sec=3", 0, touchSummary, Boolean.TRUE.equals(touchActive));

            long sdkStart = System.nanoTime();
            client.setAlarmEnabled(0, currentActive);
            long sdkMs = elapsedMs(sdkStart);

            // O SDK não expõe o 503 que absorveu: a prova é indireta (toque confirmado antes + a chamada de
            // fato esperou o Retry-After). Sem as duas coisas o trace não afirma nenhum 503.
            boolean busyObserved = isBusyObserved(touchActive, sdkMs);
            String sdkSummary;
            if (busyObserved) {
                sdkSummary = "SDK recebeu 503 Display in use, aguardou o Retry-After e concluiu o retry automaticamente (" + sdkMs + " ms)";
            } else if (!Boolean.TRUE.equals(touchActive)) {
                sdkSummary = "Nenhum 503 observado: o toque não foi confirmado; a chamada concluiu em " + sdkMs + " ms";
            } else {
                sdkSummary = "Nenhum 503 observado: a chamada concluiu em " + sdkMs + " ms, menos que a espera de " + BUSY_RETRY_MIN_MS + " ms do Retry-After";
            }
            addTrace("SDK -> SIMUT", "client.setAlarmEnabled(0, " + currentActive + ")", sdkMs, sdkSummary, true);

            fetchAndPersist(uid, client, "Após recuperação automática de 503");

            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", true);
            res.put("elapsedMs", sdkMs);
            res.put("busyObserved", busyObserved);
            sendJson(ex, 200, res);
            return;
        }

        // POST /api/lab/devices/{uid}/sim/reset
        if (route == DeviceRoute.SIM_RESET) {
            HttpResponse<String> resetResp;
            try {
                resetResp = callSimulator("POST", target.baseUrl() + "/_sim/reset", "");
            } catch (IOException e) {
                String message = simulatorUnreachableMessage(uid, e);
                addTrace("Browser -> Simulador", "POST /_sim/reset", elapsedMs(reqStart), message, false);
                sendJsonError(ex, 502, "SimulatorError", message);
                return;
            }
            if (resetResp.statusCode() != 200) {
                sendJsonError(ex, 502, "SimulatorError", "Falha ao resetar simulador");
                return;
            }
            DeviceSnapshot snap = fetchAndPersist(uid, client, "Placa simulada restaurada ao estado inicial");
            addTrace("Browser -> Simulador", "POST /_sim/reset", elapsedMs(reqStart),
                uid + " restaurado ao estado de fábrica e ressincronizado", true);
            sendJson(ex, 200, Map.of("ok", true, "cfgCrc", snap.status().cfgCrc()));
            return;
        }

        // matchDeviceRoute só devolve rotas tratadas acima (ou o panel-edit, que nem chega aqui).
        throw new IllegalStateException("Rota de aparelho sem tratamento: " + route);
    }

    /** POST /api/lab/devices/{uid}/sim/panel-edit (sem a trava do aparelho: ver {@link #handleDeviceRoute}). */
    private void handlePanelEdit(HttpExchange ex, String uid, DeviceTarget target, String rawBody, long reqStart)
        throws IOException {
        // O corpo segue para o simulador: passa pelo parser do lab (profundidade, tipo objeto) e é reserializado
        // em vez de repassar bytes de origem desconhecida.
        String payload = rawBody.isBlank()
            ? "{\"slot\":0,\"temp\":[3.0,7.0],\"maint\":300,\"user\":\"display\"}"
            : LabJson.stringify(parseJsonObject(rawBody));
        String beforeCfg = getCurrentCfgCrc(uid);
        HttpResponse<String> simResp;
        try {
            simResp = callSimulator("POST", target.baseUrl() + "/_sim/panel_edit", payload);
        } catch (IOException e) {
            String message = simulatorUnreachableMessage(uid, e);
            addTrace("Browser -> Simulador", "POST /_sim/panel_edit", elapsedMs(reqStart), message, false);
            sendJsonError(ex, 502, "SimulatorError", message);
            return;
        }
        boolean simOk = simResp.statusCode() == 200;
        Object simJson = parseLenient(simResp.body());
        String deviceCfg = (simJson instanceof Map<?, ?> m && m.get("cfg") != null) ? String.valueOf(m.get("cfg")) : null;
        addTrace("Browser -> Simulador", "POST /_sim/panel_edit", elapsedMs(reqStart),
            "Operador alterou configuração direto na tela física de " + uid, simOk);

        // O simulador dispara o webhook X-SIMUT-Cfg antes de responder e a equalização roda no registry:
        // observa o banco até ele chegar ao CRC novo do aparelho, sem dormir um tempo fixo.
        String afterCfg = beforeCfg;
        long waitStart = System.nanoTime();
        if (simOk && deviceCfg != null) {
            for (int i = 0; i < PANEL_EDIT_POLLS; i++) {
                afterCfg = getCurrentCfgCrc(uid);
                if (deviceCfg.equalsIgnoreCase(afterCfg)) {
                    break;
                }
                sleepMs(PANEL_EDIT_POLL_MS);
            }
        }
        boolean crcChanged = isCrcChanged(beforeCfg, afterCfg, deviceCfg);
        if (crcChanged) {
            // "O banco passou" só vale com o arquivo gravado: a sync põe o snapshot novo na memória antes de gravar, e uma
            // gravação que falhou deixava este anúncio falso. flushDbState espera a gravação em curso e grava o que faltar; se o
            // arquivo não gravar, a falha sobe para o route() (500 DbStateWriteFailed), como no webhook e no sync.
            flushDbState(currentStateVersion());
        }
        if (simOk) {
            String summary;
            boolean ok = true;
            if (crcChanged) {
                summary = "Equalização concluída: o banco passou de cfg=" + beforeCfg + " para cfg=" + afterCfg
                    + " (webhook X-SIMUT-Cfg + syncIfConfigChangedAsync)";
            } else if (deviceCfg == null) {
                summary = "O simulador não informou o CRC novo (cfg): não dá para confirmar a equalização";
                ok = false;
            } else if (deviceCfg.equalsIgnoreCase(beforeCfg)) {
                summary = "A edição não alterou o CRC do aparelho (cfg=" + deviceCfg + "): não havia o que equalizar";
            } else {
                summary = "O banco continua em cfg=" + afterCfg + " e o aparelho está em cfg=" + deviceCfg + " depois de "
                    + (PANEL_EDIT_POLLS * PANEL_EDIT_POLL_MS) + " ms: a equalização não ocorreu (cooldown do registry, falha na sync ou webhook recusado); veja as entradas vizinhas do trace";
                ok = false;
            }
            addTrace("SIMUT -> Webhook", "equalização do banco", elapsedMs(waitStart), summary, ok);
        }

        Map<String, Object> res = new LinkedHashMap<>();
        res.put("ok", simOk);
        res.put("simResponse", simJson);
        res.put("equalizedCfg", afterCfg);
        res.put("crcChanged", crcChanged);
        sendJson(ex, simResp.statusCode(), res);
    }

    private void handleWebhook(HttpExchange ex, long reqStart) throws IOException {
        Headers h = ex.getRequestHeaders();
        // O firmware nunca manda Origin; um navegador sempre manda em POST cross-site (form, fetch no-cors).
        // Recusar qualquer Origin fecha a porta para um site qualquer injetar eventos e disparar syncs.
        if (h.getFirst("Origin") != null) {
            sendJsonError(ex, 403, "ForbiddenOrigin",
                "O webhook do firmware não envia o cabeçalho Origin; requisição de navegador recusada");
            return;
        }
        String uid = h.getFirst("X-SIMUT-Uid");
        if (uid == null || uid.isBlank()) {
            sendJsonError(ex, 400, "MissingDeviceUid", "Cabeçalho X-SIMUT-Uid ausente");
            return;
        }
        if (findTarget(uid) == null) {
            sendJsonError(ex, 404, "NotFound", "Aparelho desconhecido: " + uid);
            return;
        }
        String incomingCfg = h.getFirst("X-SIMUT-Cfg");
        String rawBody = readRequestBody(ex);
        String lastKnownCfg = getCurrentCfgCrc(uid);

        // O JSON é validado aqui, antes de qualquer gravação: um corpo inválido é 400 e não deixa rastro.
        Map<String, Object> eventRecord =
            webhookEventRecord(TIME_FMT.format(Instant.now()), uid, incomingCfg, lastKnownCfg, rawBody);

        // O arquivo é o "banco": o evento aceito precisa estar nele quando a resposta sair, não só na memória.
        // Webhooks que chegam juntos dividem a mesma gravação (ver flushDbState). Se a gravação falhar, a falha só é guardada
        // aqui: o webhook foi aceito, então o trace e a sync acontecem do mesmo jeito, e a falha sobe depois, para o route()
        // responder 500. Subir já aqui pulava a sync, e um webhook com X-SIMUT-Cfg novo deixava a memória e o painel no cfg
        // antigo até outro webhook ou um "Sincronizar".
        DbStateWriteException writeFailure = null;
        try {
            flushDbState(recordWebhookEvent(eventRecord));
        } catch (DbStateWriteException e) {
            writeFailure = e;
        }

        addTrace("SIMUT -> Webhook", "POST /webhook/simut", elapsedMs(reqStart),
            "Webhook recebido de " + uid + " com X-SIMUT-Cfg=" + shortCfg(incomingCfg)
                + " (banco tinha " + (lastKnownCfg != null ? lastKnownCfg : "null") + ")",
            true);

        // O carimbo de ordem é tomado AGORA, antes de a sync ler o aparelho: tudo o que o webhook anuncia já tinha
        // acontecido neste instante, então qualquer leitura que COMEÇOU depois dele já inclui isso (ver persistSnapshot).
        CompletableFuture<Boolean> fut = registry.syncIfConfigChangedAsync(
            uid,
            incomingCfg,
            lastKnownCfg,
            webhookSnapshotSink(uid, System.nanoTime())
        );
        // A falha da sync roda em outra thread e o webhook já respondeu: sem este gancho ela seria invisível.
        fut.whenComplete((ran, error) -> reportEqualization(uid, incomingCfg, lastKnownCfg, ran, error));

        if (writeFailure != null) {
            throw writeFailure;
        }

        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("ok", true);
        resp.put("uid", uid);
        resp.put("incomingCfg", incomingCfg);
        resp.put("syncTriggered", wasSyncTriggered(fut));
        sendJson(ex, 200, resp);
    }

    /**
     * O que a sincronização disparada por um webhook faz com o snapshot que leu. {@code syncRequestedAtNanos} é o
     * carimbo de ordem (ver {@link #persistSnapshot}): o do pedido da sync, não o do fim da leitura. Com o carimbo do fim,
     * uma thread da sync parada entre ler e carimbar (ela não pega a trava do aparelho) levava um snapshot lido ANTES de
     * um pedido do painel a ser gravado como mais novo que o do painel.
     */
    Consumer<DeviceSnapshot> webhookSnapshotSink(String uid, long syncRequestedAtNanos) {
        return snapshot -> {
            boolean stored = persistSnapshot(uid, snapshot, "Equalização automática via X-SIMUT-Cfg", syncRequestedAtNanos);
            addTrace("SDK -> SIMUT", "syncIfConfigChangedAsync(" + uid + ")", 0,
                stored
                    ? "Equalização concluída: banco atualizado para cfg=" + snapshot.status().cfgCrc()
                    : "Equalização descartada: o banco já tinha um snapshot mais novo que este (cfg=" + snapshot.status().cfgCrc() + ")",
                stored);
        };
    }

    /**
     * Registro de um webhook aceito, como fica na lista e no banco. O JSON é validado por inteiro (inválido ou fundo
     * demais é {@link IllegalArgumentException}, 400, e nada é gravado), mas só cabe aqui o que cabe em
     * {@value #WEBHOOK_PREVIEW_BYTES} bytes: um evento pequeno fica como veio (a lista de objetos), um grande vira o
     * começo do JSON compacto, com {@code eventsTruncated} e o tamanho original do corpo em {@code payloadBytes}.
     */
    static Map<String, Object> webhookEventRecord(
        String receivedAt, String uid, String incomingCfg, String previousDbCfg, String rawBody
    ) {
        Object parsed = rawBody.isBlank() ? List.of() : LabJson.parse(rawBody);
        Map<String, Object> record = new LinkedHashMap<>();
        record.put("receivedAt", receivedAt);
        record.put("uid", uid);
        record.put("incomingCfg", shortCfg(incomingCfg));
        record.put("previousDbCfg", previousDbCfg);
        String compact = LabJson.stringify(parsed);
        if (compact.getBytes(StandardCharsets.UTF_8).length <= WEBHOOK_PREVIEW_BYTES) {
            record.put("events", parsed);
        } else {
            record.put("events", truncateUtf8(compact, WEBHOOK_PREVIEW_BYTES));
            record.put("eventsTruncated", true);
            record.put("payloadBytes", rawBody.getBytes(StandardCharsets.UTF_8).length);
        }
        return record;
    }

    /** O começo do texto que cabe em {@code maxBytes} bytes UTF-8, sem partir um caractere (nem um par substituto). */
    static String truncateUtf8(String text, int maxBytes) {
        int bytes = 0;
        int end = 0;
        while (end < text.length()) {
            int codePoint = text.codePointAt(end);
            int size = codePoint < 0x80 ? 1 : codePoint < 0x800 ? 2 : codePoint < 0x10000 ? 3 : 4;
            if (bytes + size > maxBytes) {
                break;
            }
            bytes += size;
            end += Character.charCount(codePoint);
        }
        return text.substring(0, end);
    }

    private static String shortCfg(String cfg) {
        return cfg == null ? null : truncateUtf8(cfg, CFG_DISPLAY_BYTES);
    }

    /** Põe o evento na frente da lista (o mais antigo sai ao passar do limite). @return a versão do estado depois disso. */
    private long recordWebhookEvent(Map<String, Object> eventRecord) {
        synchronized (stateLock) {
            webhookEvents.add(0, eventRecord);
            while (webhookEvents.size() > MAX_WEBHOOK_EVENTS) {
                webhookEvents.remove(webhookEvents.size() - 1);
            }
            return ++stateVersion;
        }
    }

    private void reportEqualization(String uid, String incomingCfg, String lastKnownCfg, Boolean ran, Throwable error) {
        if (error != null) {
            Throwable cause = (error instanceof CompletionException && error.getCause() != null) ? error.getCause() : error;
            String detail = cause.getClass().getSimpleName() + (cause.getMessage() != null ? ": " + cause.getMessage() : "");
            System.err.println("[SimutLabServer] Falha na equalização assíncrona de " + uid + ": " + detail);
            String summary;
            if (cause instanceof DbStateWriteException writeFailure) {
                // A sync leu o aparelho e persistSnapshot já pôs o snapshot novo na memória (e no painel) antes de gravar:
                // quem ficou para trás é o arquivo, não o cfg que o lab mostra. O motivo é o da gravação que falhou.
                summary = "Equalização de " + uid + ": o aparelho foi lido e o cfg=" + getCurrentCfgCrc(uid)
                    + " já está na memória do lab e no painel, mas o db_state.json não foi gravado: " + writeFailure.reason()
                    + ". O arquivo continua sem o cfg novo; corrija a pasta e sincronize o aparelho para gravá-lo.";
            } else {
                summary = "Falha na equalização assíncrona de " + uid + " (" + detail + "); o banco continua em cfg=" + lastKnownCfg;
            }
            addTrace("SDK -> SIMUT", "syncIfConfigChangedAsync(" + uid + ")", 0, summary, false);
        } else if (Boolean.FALSE.equals(ran) && incomingCfg != null && !incomingCfg.equalsIgnoreCase(lastKnownCfg)) {
            // false com CRC diferente só acontece por cooldown: o registry não buscou nada.
            addTrace("SDK -> SIMUT", "registry.setSyncCooldown(" + WEBHOOK_SYNC_COOLDOWN.toMillis() + " ms)", 0,
                "Equalização de " + uid + " suprimida pelo cooldown do registry (webhook com cfg=" + shortCfg(incomingCfg)
                    + ", banco em cfg=" + lastKnownCfg + ")", true);
        }
    }

    /**
     * {@code true} se uma sincronização foi disparada (ou já estava em andamento para este aparelho).
     * {@link CompletableFuture#getNow} lança {@code CompletionException} num future que já falhou, o que
     * transformava um webhook aceito em 500: aqui o future falho conta como "não disparada" e a falha é
     * relatada por {@link #reportEqualization}.
     */
    static boolean wasSyncTriggered(CompletableFuture<Boolean> fut) {
        if (!fut.isDone()) {
            return true;
        }
        if (fut.isCompletedExceptionally()) {
            return false;
        }
        return Boolean.TRUE.equals(fut.getNow(Boolean.FALSE));
    }

    private DeviceSnapshot fetchAndPersist(String uid, SimutClient client, String reason) {
        return readAndPersist(uid, client::fetchSnapshot, reason);
    }

    /** Lê o snapshot e o grava; o carimbo de ordem é tomado ANTES da leitura (ver {@link #persistSnapshot}). */
    DeviceSnapshot readAndPersist(String uid, Supplier<DeviceSnapshot> read, String reason) {
        long readStartedAt = System.nanoTime();
        DeviceSnapshot snap = read.get();
        persistSnapshot(uid, snap, reason, readStartedAt);
        return snap;
    }

    /**
     * Grava o snapshot como o mais recente do aparelho, a menos que um mais novo já esteja gravado. A ordem é a do
     * CARIMBO de cada snapshot, tomado antes de a leitura começar (ou, no webhook, quando a sync foi pedida), e não a de
     * quando ela terminou: uma leitura que começou depois de outra já inclui tudo o que existia no começo dela, e um
     * carimbo de fim, tomado por uma thread que pode ficar parada entre ler e carimbar, deixava um snapshot velho passar
     * por novo. O que muda no aparelho entre as duas leituras chega por webhook próprio.
     *
     * @param readStartedAtNanos instante {@code nanoTime} anterior à leitura do snapshot (o carimbo de ordem)
     * @return {@code false} se foi descartado por ser mais antigo que o gravado
     * @throws DbStateWriteException se o arquivo não pôde ser gravado (o snapshot continua na memória e entra na próxima gravação)
     */
    private boolean persistSnapshot(String uid, DeviceSnapshot snapshot, String reason, long readStartedAtNanos) {
        String now = Instant.now().toString();
        long version;
        synchronized (stateLock) {
            Long newest = snapshotFetchedAtNanos.get(uid);
            if (newest != null && readStartedAtNanos - newest < 0) {
                return false;
            }
            snapshotFetchedAtNanos.put(uid, readStartedAtNanos);
            latestSnapshots.put(uid, snapshot);
            lastSyncAtByUid.put(uid, now);
            version = ++stateVersion;
        }
        flushDbState(version); // lança DbStateWriteException se não gravar: o "sucesso" abaixo só sai com o arquivo gravado
        addTrace("Backend -> Banco", "db_state.json", 0,
            uid + ": " + reason + " (cfg=" + snapshot.status().cfgCrc() + ")", true);
        return true;
    }

    /**
     * Garante que o {@code db_state.json} mostre um estado pelo menos tão novo quanto {@code version}, e só grava se
     * ainda não mostrar. Quem pega a trava do arquivo grava o estado MAIS NOVO que existe nesse instante (não o do
     * seu próprio pedido); os que esperavam a trava encontram a sua mudança já gravada e voltam sem tocar no disco.
     * Isso junta webhooks e sincronizações simultâneos numa só gravação e impede que um estado velho sobrescreva um
     * novo. O pedido só volta depois de o arquivo ter a sua mudança; se a gravação falhar, lança {@link DbStateWriteException} e
     * a falha chega à resposta (a mudança continua na memória e entra no arquivo na próxima gravação que der certo).
     *
     * <p>A gravação é feita fora do {@code stateLock}: só montar o mapa do banco (memória) fica por dentro dele.
     */
    /** A versão do estado em memória agora: o que {@link #flushDbState(long)} precisa garantir no arquivo. */
    private long currentStateVersion() {
        synchronized (stateLock) {
            return stateVersion;
        }
    }

    private void flushDbState(long version) {
        synchronized (dbFileLock) {
            if (writtenVersion >= version) {
                return;
            }
            long newest;
            Map<String, Object> db;
            synchronized (stateLock) {
                newest = stateVersion;
                db = buildDbStateLocked();
            }
            writeDbFile(LabJson.stringifyPretty(db) + "\n");
            // Só depois de gravar: uma gravação que falhou não conta como feita, e o próximo pedido, mesmo o de uma versão que a
            // falha já tentou, grava de novo em vez de voltar como se o arquivo estivesse em dia.
            writtenVersion = newest;
            dbWrites++;
        }
    }

    /**
     * Grava em arquivo temporário e troca por rename atômico: quem lê {@code db_state.json} (o painel, um
     * {@code tail}, outro processo) vê o arquivo anterior inteiro ou o novo inteiro, nunca um truncado. Só é chamado
     * com o {@code dbFileLock}: o arquivo temporário é um só.
     *
     * @throws DbStateWriteException se não conseguiu gravar (pasta sem permissão, disco cheio...)
     */
    private void writeDbFile(String json) {
        Path tmp = dbFile.resolveSibling(dbFile.getFileName() + ".tmp");
        try {
            Files.createDirectories(dataDir);
            Files.writeString(tmp, json, StandardCharsets.UTF_8);
            Files.move(tmp, dbFile, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (IOException e) {
            String reason = describeDbWriteCause(dataDir, e);
            DbStateWriteException failure = new DbStateWriteException(dbWriteFailureMessage(reason), reason, e);
            System.err.println("[SimutLabServer] " + failure.getMessage());
            throw failure;
        }
    }

    /** O que o operador lê quando o {@code db_state.json} não é gravado: o que houve, em que pasta e o que fazer. */
    static String describeDbWriteFailure(Path dataDir, IOException e) {
        return dbWriteFailureMessage(describeDbWriteCause(dataDir, e));
    }

    private static String dbWriteFailureMessage(String reason) {
        return "O db_state.json não foi gravado: " + reason
            + ". O estado novo está só na memória; corrija a pasta e sincronize o aparelho para gravá-lo.";
    }

    /**
     * O motivo da falha, com a pasta. A mensagem do {@code AccessDeniedException} é só o caminho do arquivo, então o motivo é dito
     * pela classe; nas outras o motivo é o que o sistema informou ({@code FileSystemException#getReason}) ou, sem ele, o nome da
     * exceção.
     */
    private static String describeDbWriteCause(Path dataDir, IOException e) {
        String cause;
        if (e instanceof AccessDeniedException) {
            cause = "o laboratório não tem permissão de escrita em " + dataDir;
        } else {
            String reason;
            if (e instanceof FileSystemException fse && fse.getReason() != null) {
                reason = fse.getReason();
            } else if (e instanceof FileSystemException || e.getMessage() == null) {
                reason = e.getClass().getSimpleName();
            } else {
                reason = e.getMessage();
            }
            cause = "o sistema recusou a gravação em " + dataDir + " (" + reason + ")";
        }
        return cause;
    }

    /**
     * A falha de gravação de uma rota que acabou de pedir ao aparelho uma senha temporária (criar usuário, redefinir senha). O aparelho
     * a mostra uma única vez e ela só viaja na resposta: sem o banco gravado a resposta é um 500 que não a leva, e nem ela, nem o
     * trace, nem o log a trazem. Por isso a mensagem não cala o que houve: o que o aparelho já fez, por que a gravação falhou, por que
     * a senha não aparece e o que fazer.
     */
    private static DbStateWriteException withoutTemporaryPassword(DbStateWriteException failure, String doneOnTheDevice) {
        return new DbStateWriteException(doneOnTheDevice + ", mas o db_state.json não foi gravado: " + failure.reason()
            + ". Por isso a senha temporária não é mostrada: corrija a pasta e redefina a senha dessa conta.",
            failure.reason(), failure.getCause());
    }

    /** Início da mensagem que o SDK dá a um PIN que a política do aparelho recusa antes de enviá-lo ({@code preparePinForWrite}). */
    static final String SDK_PIN_POLICY_MESSAGE = "PIN does not match active device PinPolicy";

    /**
     * {@code true} se a falha do SDK é "o PIN não segue a política do aparelho". O SDK a lança como
     * {@link SimutException} simples (sem código HTTP e sem subtipo), então só a mensagem a distingue das falhas de
     * rede ou do aparelho, que continuam 502.
     */
    static boolean isPinPolicyViolation(SimutException e) {
        return e.getClass() == SimutException.class
            && e.getStatusCode() == 0
            && e.getMessage() != null
            && e.getMessage().startsWith(SDK_PIN_POLICY_MESSAGE);
    }

    /** O que o operador precisa saber para corrigir o PIN, na forma que o painel mostra a política. */
    static String describePinPolicy(PinPolicy policy) {
        return "de " + policy.minLen() + " a " + policy.maxLen() + " caracteres, "
            + (policy.alphabet() == 1 ? "números (0-9) e letras de A a Z (minúsculas viram maiúsculas)" : "somente números (0-9)");
    }

    /**
     * Um PIN fora da política é erro do PEDIDO (400, a mensagem diz a regra), não do aparelho (502). Qualquer outra
     * falha passa como veio. A política é lida de novo para a mensagem citar a regra de agora; se a leitura falhar,
     * vale a do último snapshot, e sem ela a mensagem manda olhar a política na aba de usuários.
     */
    private RuntimeException explainPinFailure(SimutException e, String uid, SimutClient client) {
        if (!isPinPolicyViolation(e)) {
            return e;
        }
        PinPolicy policy = null;
        try {
            policy = client.getPinPolicy();
        } catch (RuntimeException ignored) {
            DeviceSnapshot cached = getSnapshot(uid);
            if (cached != null) {
                policy = cached.pinPolicy();
            }
        }
        String rule = policy != null
            ? "A regra do aparelho é " + describePinPolicy(policy) + "."
            : "Veja a política de PIN na aba de usuários.";
        return new IllegalArgumentException("O PIN não segue a política de PIN do aparelho. " + rule + " Informe outro PIN.");
    }

    /**
     * Recusa reset/exclusão da conta que o lab usa para entrar nos aparelhos: sem ela o lab perde o acesso
     * (a senha nova só chega ao operador, não ao SimutConfig). A leitura é nova: o id pode ter mudado
     * desde o último snapshot.
     */
    private void rejectServiceAccount(SimutClient client, int userId, String consequence) {
        for (SimutUser u : client.listUsers()) {
            // equals would do as well, and no test can tell them apart: the device logs in by the exact name
            // (PasswordCheck.h) and refuses an account whose name differs from another only in ASCII case
            // (equalsIgnoreCase in WebManager_Commit.cpp), so a working lab's serviceUser IS the device's name and no
            // other account differs from it only by case. Ignoring case is kept as the defensive spelling.
            if (u.id() == userId && u.name() != null && u.name().equalsIgnoreCase(serviceUser)) {
                throw new ServiceAccountProtectedException("A conta '" + u.name()
                    + "' é a que o laboratório usa para falar com o aparelho. " + consequence
                    + " faria o lab perder o acesso; use outra conta de teste.");
            }
        }
    }

    /** O estado do alarme do sensor do slot na lista lida do aparelho; sem sensor ativo no slot é {@link DeviceStateConflictException}. */
    static boolean alarmActiveOf(List<SimutSensor> sensors, int slot) {
        for (SimutSensor sensor : sensors) {
            if (sensor.slot() == slot && sensor.active()) {
                return sensor.alarmsActive();
            }
        }
        throw new DeviceStateConflictException("O slot " + slot + " não tem sensor ativo, e o teste de 503 reaplica o "
            + "estado do alarme desse slot. Ative um sensor nele (ou restaure a placa) e tente de novo; o aparelho não foi alterado.");
    }

    /** {@code touch_active} do simulador; {@code null} quando não foi possível ler (recusa, não ausência). */
    private Boolean readTouchActive(DeviceTarget t) {
        try {
            HttpResponse<String> resp = callSimulator("GET", t.baseUrl() + "/_sim/state", null);
            if (resp.statusCode() == 200
                && parseLenient(resp.body()) instanceof Map<?, ?> m
                && m.get("touch_active") instanceof Boolean active) {
                return active;
            }
        } catch (IOException | RuntimeException ignored) {
            // sem leitura: o chamador trata como "não confirmado"
        }
        return null;
    }

    private static Object parseLenient(String json) {
        try {
            return LabJson.parse(json);
        } catch (IllegalArgumentException e) {
            return json;
        }
    }

    /**
     * O 503 só foi observado se o aparelho estava em toque antes da chamada E o SDK de fato esperou o
     * Retry-After. O SDK repete sozinho e não expõe o 503, então a prova é esta soma.
     */
    static boolean isBusyObserved(Boolean touchActiveBefore, long elapsedMs) {
        return Boolean.TRUE.equals(touchActiveBefore) && elapsedMs >= BUSY_RETRY_MIN_MS;
    }

    /** O CRC "mudou" só se o banco saiu do CRC antigo e chegou ao CRC novo do aparelho. */
    static boolean isCrcChanged(String beforeCfg, String afterCfg, String deviceCfg) {
        if (afterCfg == null || deviceCfg == null) {
            return false;
        }
        return afterCfg.equalsIgnoreCase(deviceCfg) && !afterCfg.equalsIgnoreCase(beforeCfg);
    }

    private Map<String, Object> buildDbStateLocked() {
        List<Map<String, Object>> devicesRows = new ArrayList<>();
        List<Map<String, Object>> sensorsRows = new ArrayList<>();
        List<Map<String, Object>> usersRows = new ArrayList<>();

        for (DeviceTarget t : targets) {
            DeviceSnapshot snap = latestSnapshots.get(t.uid());
            if (snap == null) {
                continue;
            }
            DeviceStatus st = snap.status();
            Map<String, Object> dRow = new LinkedHashMap<>();
            dRow.put("uid", st.uid());
            dRow.put("label", t.label());
            dRow.put("host", t.host());
            dRow.put("port", t.port());
            dRow.put("cfg_crc", st.cfgCrc());
            dRow.put("firmware_version", st.version());
            dRow.put("last_sync_at", lastSyncAtByUid.get(t.uid()));
            devicesRows.add(dRow);

            for (SimutSensor s : snap.sensors()) {
                if (!s.active()) {
                    continue;
                }
                Map<String, Object> sRow = new LinkedHashMap<>();
                sRow.put("device_uid", st.uid());
                sRow.put("slot", s.slot());
                sRow.put("type_name", s.typeName());
                sRow.put("hw_id", s.hwId());
                sRow.put("rom", s.rom());
                sRow.put("friendly_name", s.name());
                sRow.put("alarms_active", s.alarmsActive());
                sRow.put("maint_rem_sec", s.maintRemainingSec());
                Map<String, Object> limMap = new LinkedHashMap<>();
                for (Map.Entry<String, ChannelLimit> e : s.limits().entrySet()) {
                    limMap.put(e.getKey(), List.of(e.getValue().min(), e.getValue().max()));
                }
                sRow.put("limits", limMap);
                sensorsRows.add(sRow);
            }

            for (SimutUser u : snap.users()) {
                Map<String, Object> uRow = new LinkedHashMap<>();
                uRow.put("device_uid", st.uid());
                uRow.put("simut_user_id", u.id());
                uRow.put("username", u.name());
                uRow.put("perms_mask", u.perms());
                uRow.put("has_pin", u.hasPin());
                usersRows.add(uRow);
            }
        }

        Map<String, Object> db = new LinkedHashMap<>();
        db.put("simut_devices", devicesRows);
        db.put("simut_sensors", sensorsRows);
        db.put("simut_users", usersRows);
        db.put("webhook_events", new ArrayList<>(webhookEvents));
        return db;
    }

    private Map<String, Object> buildOverviewPayload() {
        List<Map<String, Object>> devicesOut = new ArrayList<>();
        for (DeviceTarget t : targets) {
            Map<String, Object> d = new LinkedHashMap<>();
            d.put("uid", t.uid());
            d.put("label", t.label());
            d.put("host", t.host());
            d.put("port", t.port());
            d.put("simState", fetchSimState(t));

            DeviceSnapshot snap;
            String lastSync;
            synchronized (stateLock) {
                snap = latestSnapshots.get(t.uid());
                lastSync = lastSyncAtByUid.get(t.uid());
            }
            d.put("lastSyncAt", lastSync);
            if (snap != null) {
                d.put("status", serializeStatus(snap.status()));
                d.put("pinPolicy", serializePinPolicy(snap.pinPolicy()));
                d.put("sensors", serializeSensors(snap.sensors(), snap.status().sensors()));
                d.put("users", serializeUsers(snap.users()));
            } else {
                d.put("status", null);
                d.put("pinPolicy", null);
                d.put("sensors", List.of());
                d.put("users", List.of());
            }
            devicesOut.add(d);
        }

        Map<String, Object> dbState;
        List<Map<String, Object>> webhooksCopy;
        List<Map<String, Object>> traceCopy;
        synchronized (stateLock) {
            dbState = buildDbStateLocked();
            webhooksCopy = new ArrayList<>(webhookEvents);
            traceCopy = new ArrayList<>(traceLog);
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("backendPort", port);
        out.put("labServiceUser", serviceUser);
        out.put("dbFile", dbFile.toString());
        out.put("devices", devicesOut);
        out.put("dbState", dbState);
        out.put("webhookEvents", webhooksCopy);
        out.put("traceLog", traceCopy);
        return out;
    }

    private Map<String, Object> fetchSimState(DeviceTarget t) {
        try {
            HttpResponse<String> resp = callSimulator("GET", t.baseUrl() + "/_sim/state", null);
            if (resp.statusCode() == 200) {
                Object parsed = LabJson.parse(resp.body());
                if (parsed instanceof Map<?, ?>) {
                    @SuppressWarnings("unchecked")
                    Map<String, Object> map = (Map<String, Object>) parsed;
                    return map;
                }
            }
        } catch (Exception ignored) {
        }
        return Map.of("offline", true);
    }

    private Map<String, Object> serializeStatus(DeviceStatus st) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("uid", st.uid());
        m.put("name", st.name());
        m.put("version", st.version());
        m.put("env", st.env());
        m.put("cfgCrc", st.cfgCrc());
        m.put("ip", st.ip());
        m.put("uptimeMs", st.uptimeMs());
        m.put("pendingTelemetry", st.pendingTelemetry());
        m.put("ntpSynced", st.ntpSynced());
        return m;
    }

    private Map<String, Object> serializePinPolicy(PinPolicy p) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("minLen", p.minLen());
        m.put("maxLen", p.maxLen());
        m.put("keypad", p.keypad());
        m.put("alphabet", p.alphabet());
        return m;
    }

    private List<Map<String, Object>> serializeSensors(List<SimutSensor> sensors, List<LiveReading> liveReadings) {
        Map<Integer, LiveReading> liveBySlot = new LinkedHashMap<>();
        for (LiveReading lr : liveReadings) {
            liveBySlot.put(lr.slot(), lr);
        }
        List<Map<String, Object>> list = new ArrayList<>();
        for (SimutSensor s : sensors) {
            if (!s.active()) {
                continue;
            }
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("slot", s.slot());
            m.put("active", s.active());
            m.put("typeCode", s.typeCode());
            m.put("typeName", s.typeName());
            m.put("pins", s.pins());
            m.put("rom", s.rom());
            m.put("hwId", s.hwId());
            m.put("name", s.name());
            m.put("alarmsActive", s.alarmsActive());
            m.put("maintRemainingSec", s.maintRemainingSec());

            Map<String, Object> lims = new LinkedHashMap<>();
            for (Map.Entry<String, ChannelLimit> e : s.limits().entrySet()) {
                Map<String, Object> pair = new LinkedHashMap<>();
                pair.put("min", e.getValue().min());
                pair.put("max", e.getValue().max());
                lims.put(e.getKey(), pair);
            }
            m.put("limits", lims);

            LiveReading lr = liveBySlot.get(s.slot());
            if (lr != null) {
                Map<String, Object> reading = new LinkedHashMap<>();
                reading.put("calibrationBlocked", lr.calibrationBlocked());
                reading.put("tempVal", lr.tempVal());
                reading.put("hum", lr.hum());
                reading.put("press", lr.press());
                m.put("live", reading);
            } else {
                m.put("live", null);
            }
            list.add(m);
        }
        return list;
    }

    private List<Map<String, Object>> serializeUsers(List<SimutUser> users) {
        List<Map<String, Object>> list = new ArrayList<>();
        for (SimutUser u : users) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("id", u.id());
            m.put("name", u.name());
            m.put("perms", u.perms());
            m.put("permNames", SimutPermissions.describe(u.perms()));
            m.put("hasPin", u.hasPin());
            list.add(m);
        }
        return list;
    }

    /**
     * O simulador do aparelho não respondeu ao controle direto (`/_sim/...`), que não passa pelo SDK: a falha de rede
     * não é do pedido nem um erro inesperado do lab, então vira 502 SimulatorError em vez de 500 com pilha no log, e a
     * mensagem diz o que fazer. As rotas que falam pelo SDK já respondem 502 SimutException nesse caso.
     */
    private static String simulatorUnreachableMessage(String uid, IOException e) {
        String detail = (e.getMessage() != null && !e.getMessage().isBlank())
            ? e.getMessage()
            : e.getClass().getSimpleName();
        return "O simulador do aparelho " + uid + " não respondeu (" + detail
            + "). Suba o simulador de novo com bash lab/start_lab.sh e repita a ação.";
    }

    private HttpResponse<String> callSimulator(String method, String url, String jsonBody) throws IOException {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(url))
            .timeout(Duration.ofSeconds(5));
        if ("POST".equals(method)) {
            b.header("Content-Type", "application/json; charset=utf-8");
            b.POST(HttpRequest.BodyPublishers.ofString(jsonBody != null ? jsonBody : "", StandardCharsets.UTF_8));
        } else {
            b.GET();
        }
        try {
            return simControlHttp.send(b.build(), HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Chamada ao simulador interrompida", e);
        }
    }

    private DeviceTarget findTarget(String uid) {
        if (uid == null) {
            return null;
        }
        for (DeviceTarget t : targets) {
            if (t.uid().equals(uid)) {
                return t;
            }
        }
        return null;
    }

    private String getCurrentCfgCrc(String uid) {
        DeviceSnapshot snap = getSnapshot(uid);
        return snap != null ? snap.status().cfgCrc() : null;
    }

    private DeviceSnapshot getSnapshot(String uid) {
        synchronized (stateLock) {
            return latestSnapshots.get(uid);
        }
    }

    private void addTrace(String direction, String sdkMethod, long durationMs, String summary, boolean ok) {
        Map<String, Object> entry = new LinkedHashMap<>();
        entry.put("time", TIME_FMT.format(Instant.now()));
        entry.put("direction", direction);
        entry.put("sdkMethod", sdkMethod);
        entry.put("durationMs", durationMs);
        entry.put("summary", summary);
        entry.put("ok", ok);
        synchronized (stateLock) {
            traceLog.addFirst(entry);
            while (traceLog.size() > MAX_TRACE_ENTRIES) {
                traceLog.removeLast();
            }
        }
    }

    private void serveIndexHtml(HttpExchange ex) throws IOException {
        Path index = webDir.resolve("index.html");
        if (!Files.isRegularFile(index)) {
            sendText(ex, 404, "text/plain; charset=utf-8", "Arquivo lab/web/index.html não encontrado");
            return;
        }
        byte[] bytes = Files.readAllBytes(index);
        String csp = contentSecurityPolicyFor(new String(bytes, StandardCharsets.UTF_8));
        sendBytes(ex, 200, "text/html; charset=utf-8", bytes, csp);
    }

    /**
     * CSP da página, calculada do HTML que está no disco para ser a mais estrita que ele aceita (os hashes
     * acompanham qualquer edição da página, sem lista para manter à mão):
     * <ul>
     *   <li>{@code default-src 'none'}: nada é carregado de fora; só {@code fetch} para a própria origem
     *       ({@code connect-src 'self'}) e imagens/fontes embutidas como {@code data:}.</li>
     *   <li>{@code script-src}: o hash SHA-256 de cada {@code <script>} inline, então um script injetado não roda.
     *       Se a página usa handlers inline ({@code onclick=} etc., no HTML ou montados em JavaScript) só resta
     *       {@code 'unsafe-inline'} (um hash junto o anularia).</li>
     *   <li>{@code style-src}: o hash de cada {@code <style>} inline. Se a página usa atributos {@code style=}
     *       (que hash de bloco não cobre), só resta {@code 'unsafe-inline'}.</li>
     * </ul>
     * Cada relaxamento vale só para o que a página usa: script e estilo são decididos separadamente.
     */
    static String contentSecurityPolicyFor(String html) {
        String scriptSrc = INLINE_HANDLER.matcher(html).find()
            ? "'unsafe-inline'"
            : inlineBlockHashes(SCRIPT_ELEMENT, html, true);
        String styleSrc = INLINE_STYLE_ATTRIBUTE.matcher(html).find()
            ? "'unsafe-inline'"
            : inlineBlockHashes(STYLE_ELEMENT, html, false);
        return "default-src 'none'; script-src " + scriptSrc + "; style-src " + styleSrc
            + "; img-src data:; font-src data:; connect-src 'self'"
            + "; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
    }

    /** {@code 'sha256-...'} de cada bloco inline que o padrão encontra (o texto é o último grupo); {@code 'none'} se não há. */
    private static String inlineBlockHashes(Pattern element, String html, boolean skipExternalSrc) {
        List<String> hashes = new ArrayList<>();
        Matcher m = element.matcher(html);
        while (m.find()) {
            if (skipExternalSrc && SRC_ATTRIBUTE.matcher(m.group(1)).find()) {
                continue; // script externo: o lab não serve arquivos além do index.html
            }
            // O navegador normaliza CR e CRLF para LF antes de calcular o hash que a CSP confere.
            String text = m.group(m.groupCount()).replace("\r\n", "\n").replace('\r', '\n');
            hashes.add("'sha256-" + sha256Base64(text) + "'");
        }
        return hashes.isEmpty() ? "'none'" : String.join(" ", hashes);
    }

    private static String sha256Base64(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
            return Base64.getEncoder().encodeToString(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 indisponível no JDK", e);
        }
    }

    private String readRequestBody(HttpExchange ex) throws IOException {
        try (InputStream is = ex.getRequestBody()) {
            byte[] bytes = is.readNBytes(MAX_REQUEST_BODY_BYTES + 1);
            if (bytes.length > MAX_REQUEST_BODY_BYTES) {
                throw new PayloadTooLargeException("Corpo da requisição excede " + MAX_REQUEST_BODY_BYTES + " bytes");
            }
            CharsetDecoder decoder = StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT);
            try {
                return decoder.decode(ByteBuffer.wrap(bytes)).toString();
            } catch (CharacterCodingException e) {
                throw new IllegalArgumentException("Corpo da requisição contém bytes inválidos em UTF-8", e);
            }
        } catch (IOException e) {
            // O cliente caiu, ou o prazo do JDK (maxRspTime) fechou a conexão com o corpo prometido e não enviado. Nada foi gravado:
            // a leitura vem antes de qualquer efeito. O caminho sai cru (percent-encoded) e cortado, para um nome longo não encher o log.
            String cause = e.getClass().getSimpleName() + (e.getMessage() != null ? ": " + e.getMessage() : "");
            throw new RequestBodyInterruptedException("Conexão encerrada no meio do corpo de " + ex.getRequestMethod() + " "
                + truncateUtf8(String.valueOf(ex.getRequestURI().getRawPath()), 80) + " (" + cause + "): pedido descartado, nada foi gravado.", e);
        }
    }

    private boolean isAllowedHost(String host) {
        if (host == null) {
            return false;
        }
        String h = host.trim().toLowerCase(java.util.Locale.ROOT);
        if (h.equals("127.0.0.1:" + port) || h.equals("localhost:" + port)) {
            return true;
        }
        return port == 80 && (h.equals("127.0.0.1") || h.equals("localhost"));
    }

    /**
     * Rotas mutáveis exigem Origin local (quando presente), o cabeçalho customizado {@value #CSRF_HEADER}
     * e {@code Content-Type: application/json}. Sem isso, qualquer página aberta no navegador poderia
     * fazer {@code POST text/plain} para 127.0.0.1 e criar usuários nas placas.
     *
     * @return {@code null} se permitido, ou o tipo de erro.
     */
    private String checkMutatingRequest(HttpExchange ex) {
        Headers h = ex.getRequestHeaders();
        String origin = h.getFirst("Origin");
        if (origin != null) {
            String o = origin.trim().toLowerCase(java.util.Locale.ROOT);
            if (!o.equals("http://127.0.0.1:" + port) && !o.equals("http://localhost:" + port)) {
                return "ForbiddenOrigin";
            }
        }
        if (!CSRF_HEADER_VALUE.equals(h.getFirst(CSRF_HEADER))) {
            return "CsrfBlocked";
        }
        if ("POST".equals(ex.getRequestMethod())) {
            String len = h.getFirst("Content-Length");
            boolean hasBody = h.containsKey("Transfer-Encoding") || (len != null && !"0".equals(len.trim()));
            if (hasBody && !isJsonContentType(h.getFirst("Content-Type"))) {
                return "UnsupportedMediaType";
            }
        }
        return null;
    }

    /**
     * Compara o tipo (antes do {@code ;}) com {@code application/json}, ignorando caixa e espaços, e recusa
     * qualquer parâmetro {@code charset} diferente de {@code utf-8}.
     */
    static boolean isJsonContentType(String contentType) {
        if (contentType == null) {
            return false;
        }
        String[] parts = contentType.split(";");
        String type = parts[0].trim();
        if (!"application/json".equalsIgnoreCase(type)) {
            return false;
        }
        for (int i = 1; i < parts.length; i++) {
            String param = parts[i].trim();
            if (param.isEmpty()) {
                continue;
            }
            int eq = param.indexOf('=');
            if (eq > 0 && "charset".equalsIgnoreCase(param.substring(0, eq).trim())) {
                String value = param.substring(eq + 1).trim();
                if (value.length() >= 2 && value.startsWith("\"") && value.endsWith("\"")) {
                    value = value.substring(1, value.length() - 1).trim();
                }
                if (!"utf-8".equalsIgnoreCase(value)) {
                    return false;
                }
            }
        }
        return true;
    }

    private static Map<String, Object> parseJsonObject(String raw) {
        if (raw.isBlank()) {
            return new LinkedHashMap<>();
        }
        Object parsed = LabJson.parse(raw);
        if (!(parsed instanceof Map<?, ?>)) {
            throw new IllegalArgumentException("Corpo JSON deve ser um objeto");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> map = (Map<String, Object>) parsed;
        return map;
    }

    private void sendJson(HttpExchange ex, int status, Object payload) throws IOException {
        String json = LabJson.stringify(payload);
        sendText(ex, status, "application/json; charset=utf-8", json);
    }

    private void sendJsonError(HttpExchange ex, int status, String type, String message) throws IOException {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("error", message != null ? message : type);
        err.put("type", type);
        sendJson(ex, status, err);
    }

    private void sendText(HttpExchange ex, int status, String contentType, String text) throws IOException {
        sendBytes(ex, status, contentType, text.getBytes(StandardCharsets.UTF_8), CSP_API);
    }

    /** Toda resposta do lab passa por aqui: cabeçalhos de segurança, HEAD sem corpo e 204 sem corpo. */
    private void sendBytes(HttpExchange ex, int status, String contentType, byte[] bytes, String csp)
        throws IOException {
        Headers out = ex.getResponseHeaders();
        out.set("Content-Type", contentType);
        out.set("Cache-Control", "no-store");
        out.set("Content-Security-Policy", csp);
        out.set("X-Frame-Options", "DENY");
        out.set("X-Content-Type-Options", "nosniff");
        out.set("Referrer-Policy", "no-referrer");
        if (status == 204) {
            ex.sendResponseHeaders(204, -1);
            ex.close();
            return;
        }
        if ("HEAD".equalsIgnoreCase(ex.getRequestMethod())) {
            // HEAD: mesmos cabeçalhos do GET, sem corpo. O JDK recusa um tamanho positivo numa resposta a HEAD
            // (registra um WARNING e perde o Content-Length): o tamanho vai manualmente e o envio usa -1.
            out.set("Content-Length", String.valueOf(bytes.length));
            ex.sendResponseHeaders(status, -1);
            ex.close();
            return;
        }
        ex.sendResponseHeaders(status, bytes.length);
        try (OutputStream os = ex.getResponseBody()) {
            os.write(bytes);
        }
    }

    /**
     * Inteiro não negativo escrito só com dígitos ASCII, como um segmento do caminho (slot, id de usuário).
     * {@code Integer.parseInt} aceita mais: um sinal ({@code %2B0} chega ao lab decodificado como "+0", e "-0" também vale
     * 0) e dígitos de outros alfabetos (o zero arábico-índico "٠" vira 0). Um slot ou um id tem uma escrita só.
     *
     * @throws NumberFormatException se vier vazio, com qualquer outro caractere, ou acima de {@link Integer#MAX_VALUE}
     */
    private static int parseAsciiDigits(String raw) {
        if (raw.isEmpty()) {
            throw new NumberFormatException("vazio");
        }
        for (int i = 0; i < raw.length(); i++) {
            char c = raw.charAt(i);
            if (c < '0' || c > '9') {
                throw new NumberFormatException("só dígitos ASCII são aceitos, e veio o caractere U+" + String.format("%04X", (int) c));
            }
        }
        return Integer.parseInt(raw);
    }

    private static int parseIntParam(String raw, String label) {
        try {
            return parseAsciiDigits(raw);
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("Parâmetro inválido para " + label + ": " + raw);
        }
    }

    /**
     * Texto JSON obrigatório. O {@code String.valueOf} de antes aceitava qualquer tipo: {@code {"name":true}} renomeava o sensor para
     * "true" e {@code {"name":12.50}} criava o usuário "12.5".
     */
    private static String requireString(Map<String, Object> map, String key) {
        Object val = map.get(key);
        if (val instanceof String s && !s.trim().isEmpty()) {
            return s.trim();
        }
        if (val == null || val instanceof String) {
            throw new IllegalArgumentException("Campo obrigatório ausente: " + key);
        }
        throw new IllegalArgumentException(key + " precisa ser texto JSON (entre aspas); veio " + describeJsonValue(val) + ".");
    }

    /**
     * O PIN do corpo, só como texto JSON: um número perderia o zero à esquerda ({@code 0012} nem é número JSON, e {@code 12} viraria
     * "12") e {@code 12.50} viraria "12.5". Ausente, null ou em branco é {@code null}: sem PIN.
     */
    private static String optionalPin(Map<String, Object> json) {
        Object raw = json.get("pin");
        if (raw == null) {
            return null;
        }
        if (!(raw instanceof String s)) {
            throw new IllegalArgumentException("pin precisa ser texto JSON (entre aspas), porque um PIN pode começar com zero; veio "
                + describeJsonValue(raw) + ".");
        }
        String pin = s.trim();
        return pin.isEmpty() ? null : pin;
    }

    /**
     * Número finito: NaN e infinito não chegam ao SDK. Só número JSON entra, como em {@link #asInt}: o {@code Double.parseDouble}
     * de antes lia texto na sintaxe de literal do Java ({@code "0x1p2"} valia 4, {@code "1d"} valia 1 e {@code " 4 "} valia 4).
     */
    private static double asDouble(Object val) {
        if (!(val instanceof Number n)) {
            throw new IllegalArgumentException("Esperado um número JSON, sem aspas; veio " + describeJsonValue(val));
        }
        double d = n.doubleValue();
        if (!Double.isFinite(d)) {
            throw new IllegalArgumentException("Número inválido (NaN ou infinito): " + val);
        }
        return d;
    }

    /**
     * Inteiro de 32 bits sem arredondar nem truncar em silêncio: {@code Number.intValue()} transformava
     * 4294967297 em 1 e 1e999 em Integer.MAX_VALUE, e a validação posterior via o valor já deformado. Só número JSON
     * entra: o {@code Integer.parseInt} de antes aceitava o texto "60", o "+60" e dígitos de outro alfabeto ("٦٠").
     */
    private static int asInt(Object val) {
        if (val instanceof Integer i) {
            return i;
        }
        if (val instanceof Long) {
            throw new IllegalArgumentException("Inteiro fora do intervalo de 32 bits: " + val);
        }
        if (val instanceof Double d) {
            if (!Double.isFinite(d) || d != Math.rint(d) || d < Integer.MIN_VALUE || d > Integer.MAX_VALUE) {
                throw new IllegalArgumentException("Esperado um número inteiro de 32 bits, veio " + d);
            }
            return (int) d.doubleValue();
        }
        throw new IllegalArgumentException("Esperado um número inteiro JSON, sem aspas; veio " + describeJsonValue(val));
    }

    /** Máscara de permissões só com bits conhecidos: 65535 (FULL_ADMIN) e afins não criam administradores. */
    static int requireKnownPerms(Object raw) {
        int perms = asInt(raw);
        if (perms < 0 || (perms & ~SimutPermissions.ALL_BITS) != 0) {
            throw new IllegalArgumentException("perms inválido (" + perms + "): use só os bits conhecidos, de 0 a "
                + SimutPermissions.ALL_BITS + " (0x" + Integer.toHexString(SimutPermissions.ALL_BITS) + ")");
        }
        return perms;
    }

    /** As chaves que o corpo de {@code POST .../sensors/{slot}/alarms} aceita. */
    static final List<String> ALARM_KEYS = List.of("tempMin", "tempMax", "active", "maintSeconds");
    /**
     * Faixa plausível do canal de temperatura no firmware, em °C: {@code saneMin} e {@code saneMax} da linha
     * {@code CH_TEMP} de {@code SensorChannelTable.h}, contra as quais {@code WebManager_Commit.cpp} recusa um limite de
     * alarme com 400 {@value #DEVICE_CHANNEL_RANGE_ERROR}. O aparelho informa a faixa em {@code GET /api/calib}
     * ({@code channels[].min} e {@code max}), rota que o SDK ainda não lê: por isso o lab a copia. Ela só entra na
     * MENSAGEM de uma recusa que o aparelho já deu; o lab nunca recusa um pedido por causa dela, então uma faixa que mudasse
     * no firmware deixaria a mensagem desatualizada, não o pedido errado. O test_lab.py a confere contra o espelho do
     * firmware no simulador ({@code CHANNEL_RANGES}).
     */
    static final double TEMP_CHANNEL_MIN_C = -327.68;
    static final double TEMP_CHANNEL_MAX_C = 327.66;
    /** O texto exato do 400 do aparelho para um limite de alarme fora da faixa do canal (WebManager_Commit.cpp). */
    static final String DEVICE_CHANNEL_RANGE_ERROR = "Alarm limit outside channel range";
    /** Último slot de sensor do aparelho (são 16, de 0 a 15): o mesmo intervalo que o SDK confere ao renomear. */
    static final int MAX_SENSOR_SLOT = 15;

    /**
     * O que um pedido de alarmes manda mudar, já conferido ({@code null}: o campo não veio). Só existe se o pedido
     * tem pelo menos um campo e todos valem: o resto do lab nunca vê um pedido que o aparelho aplicaria em silêncio
     * pela metade, ou não aplicaria.
     */
    record AlarmRequest(int slot, Double tempMin, Double tempMax, Boolean active, Integer maintSeconds) {
        /** Os campos do pedido em texto, para o trace: só o que foi mandado aplicar. */
        String describe() {
            List<String> items = new ArrayList<>();
            if (tempMin != null) {
                items.add("limites de temperatura " + tempMin + " a " + tempMax + " °C");
            }
            if (active != null) {
                items.add(active ? "alarme ativado" : "alarme bloqueado");
            }
            if (maintSeconds != null) {
                items.add(maintSeconds == 0 ? "manutenção encerrada" : "manutenção de " + maintSeconds + " s");
            }
            return String.join("; ", items);
        }

        /** Os campos do pedido na forma da resposta ({@code applied}): só o que foi mandado aplicar. */
        Map<String, Object> applied() {
            Map<String, Object> out = new LinkedHashMap<>();
            if (tempMin != null) {
                out.put("temp", List.of(tempMin, tempMax));
            }
            if (active != null) {
                out.put("active", active);
            }
            if (maintSeconds != null) {
                out.put("maintSeconds", maintSeconds);
            }
            return out;
        }
    }

    /**
     * Confere o slot da URL e o corpo de um pedido de alarmes; não toca em aparelho. Qualquer problema é
     * {@link IllegalArgumentException} (400) com a mensagem que diz o que corrigir. Antes, {@code {}}, um {@code tempMin}
     * sozinho ou uma chave com a caixa errada ({@code tempmin}) davam 200 "atualizado" sem mudar nada, um
     * {@code "active":1} desligava o alarme ({@code Boolean.parseBoolean}), o slot 99 também dava 200 e um
     * {@code tempMin} maior ou igual ao {@code tempMax} ia ao aparelho. O firmware não troca os dois: reescreve a máxima
     * como a mínima + 0,1 (no máximo o teto do canal), sem avisar e com 200 ({@code WebManager_Commit.cpp}).
     */
    static AlarmRequest parseAlarmRequest(String slotRaw, Map<String, Object> json) {
        int slot = parseSensorSlot(slotRaw);
        List<String> unknown = new ArrayList<>();
        for (String key : json.keySet()) {
            if (!ALARM_KEYS.contains(key)) {
                unknown.add(key);
            }
        }
        if (!unknown.isEmpty()) {
            throw new IllegalArgumentException("Chave desconhecida no corpo: " + describeUnknownKeys(unknown)
                + ". As chaves aceitas são " + String.join(", ", ALARM_KEYS) + ", com essa caixa.");
        }
        if (json.isEmpty()) {
            throw new IllegalArgumentException("Nenhum campo para alterar. Envie tempMin e tempMax juntos, active (true ou false) "
                + "e/ou maintSeconds (de 0 a " + SimutClient.MAINT_MAX_SEC + ").");
        }
        Double tempMin = null;
        Double tempMax = null;
        if (json.containsKey("tempMin") != json.containsKey("tempMax")) {
            boolean hasMin = json.containsKey("tempMin");
            throw new IllegalArgumentException((hasMin ? "tempMin" : "tempMax") + " precisa vir junto com "
                + (hasMin ? "tempMax" : "tempMin") + ": envie os dois limites de temperatura, ou nenhum.");
        }
        if (json.containsKey("tempMin")) {
            tempMin = requireTemperature(json, "tempMin");
            tempMax = requireTemperature(json, "tempMax");
            // Em float, como o aparelho guarda e compara: 5 e 5.0000001 são o mesmo float, e ele reescreveria a máxima.
            float min = (float) tempMin.doubleValue();
            float max = (float) tempMax.doubleValue();
            if (min >= max) {
                String precision = tempMin < tempMax
                    ? " O aparelho guarda cada limite em float, com cerca de 7 algarismos significativos, e nessa precisão "
                        + "os dois são iguais (" + min + ")."
                    : "";
                throw new IllegalArgumentException("tempMin (" + tempMin + ") precisa ser menor que tempMax (" + tempMax
                    + ")." + precision + " Com limites iguais ou trocados o aparelho aceita o pedido e reescreve a máxima "
                    + "como mínima + 0.1 °C, sem avisar, e o alarme passa a valer outra faixa. Informe uma mínima menor que a máxima.");
            }
        }
        Boolean active = null;
        if (json.containsKey("active")) {
            if (!(json.get("active") instanceof Boolean flag)) {
                throw new IllegalArgumentException("active precisa ser true ou false (booleano JSON, sem aspas); veio "
                    + describeJsonValue(json.get("active")) + ".");
            }
            active = flag;
        }
        Integer maintSeconds = null;
        if (json.containsKey("maintSeconds")) {
            maintSeconds = requireMaintSeconds(json.get("maintSeconds"));
        }
        return new AlarmRequest(slot, tempMin, tempMax, active, maintSeconds);
    }

    /**
     * {@code true} se o aparelho recusou o pedido de alarmes porque um limite está fora da faixa do canal: um 400 cujo
     * corpo é {@code {"error":"Alarm limit outside channel range"}}. Só esse texto exato conta; outro 400 passa como veio.
     */
    static boolean isChannelRangeRefusal(SimutApiException e) {
        return e.getStatusCode() == 400
            && parseLenient(e.getResponseBody()) instanceof Map<?, ?> body
            && DEVICE_CHANNEL_RANGE_ERROR.equals(body.get("error"));
    }

    /** O que o operador lê quando o aparelho recusa limites fora da faixa do canal: o que houve, a faixa e o que corrigir. */
    static String describeChannelRangeRefusal(double tempMin, double tempMax) {
        return "O aparelho recusou os limites (tempMin " + tempMin + ", tempMax " + tempMax + "): um deles está fora da faixa "
            + "do canal de temperatura, de " + TEMP_CHANNEL_MIN_C + " a " + TEMP_CHANNEL_MAX_C + " °C. "
            + "Informe tempMin e tempMax dentro dessa faixa.";
    }

    /**
     * A recusa do aparelho que o operador corrige (limite fora da faixa do canal) sai como {@link IllegalArgumentException}
     * (400) em português, com a faixa, em vez do texto cru em inglês; qualquer outra falha passa como veio. O aparelho foi
     * chamado e recusou, então o trace registra a chamada, ao contrário das recusas do próprio lab, que nem o alcançam.
     */
    private RuntimeException explainAlarmRefusal(SimutApiException e, AlarmRequest alarm, long reqStart) {
        if (alarm.tempMin() == null || alarm.tempMax() == null || !isChannelRangeRefusal(e)) {
            return e;
        }
        String message = describeChannelRangeRefusal(alarm.tempMin(), alarm.tempMax());
        addTrace("SDK -> SIMUT", "client.updateAlarms(slot=" + alarm.slot() + ")", elapsedMs(reqStart), message, false);
        return new IllegalArgumentException(message);
    }

    private static int parseSensorSlot(String raw) {
        int slot;
        try {
            slot = parseAsciiDigits(raw);
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("Slot inválido na URL: '" + truncateUtf8(raw, 40)
                + "'. Use um número de 0 a " + MAX_SENSOR_SLOT + ".");
        }
        if (slot > MAX_SENSOR_SLOT) {
            throw new IllegalArgumentException("Slot fora do intervalo: " + slot + ". Use um número de 0 a " + MAX_SENSOR_SLOT + ".");
        }
        return slot;
    }

    private static double requireTemperature(Map<String, Object> json, String key) {
        Object raw = json.get(key);
        try {
            return asDouble(raw);
        } catch (IllegalArgumentException ignored) {
            // texto (o painel envia número), null, booleano, NaN ou infinito: cai na mensagem abaixo, que diz o que corrigir
        }
        throw new IllegalArgumentException(key + " precisa ser um número finito, em °C, escrito sem aspas; veio "
            + describeJsonValue(raw) + ".");
    }

    private static int requireMaintSeconds(Object raw) {
        String rule = "maintSeconds precisa ser um número inteiro de segundos, de 0 a " + SimutClient.MAINT_MAX_SEC
            + " (0 encerra a manutenção); veio " + describeJsonValue(raw) + ".";
        int seconds;
        try {
            seconds = asInt(raw);
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException(rule);
        }
        if (seconds < 0 || seconds > SimutClient.MAINT_MAX_SEC) {
            throw new IllegalArgumentException(rule);
        }
        return seconds;
    }

    /** As chaves desconhecidas, com a sugestão quando só a caixa difere ({@code tempmin} em vez de {@code tempMin}). */
    private static String describeUnknownKeys(List<String> unknown) {
        List<String> items = new ArrayList<>();
        for (String key : unknown) {
            String shown = "'" + truncateUtf8(key, 40) + "'";
            for (String known : ALARM_KEYS) {
                if (known.equalsIgnoreCase(key)) {
                    shown += " (quis dizer '" + known + "'?)";
                }
            }
            items.add(shown);
        }
        return String.join(", ", items);
    }

    /** Um valor JSON em poucas palavras, para dizer ao operador o que o lab recebeu no lugar do esperado. */
    private static String describeJsonValue(Object value) {
        if (value == null) {
            return "null";
        }
        if (value instanceof String s) {
            return "o texto \"" + truncateUtf8(s, 40) + "\"";
        }
        if (value instanceof Map<?, ?>) {
            return "um objeto";
        }
        if (value instanceof List<?>) {
            return "uma lista";
        }
        return String.valueOf(value);
    }

    /**
     * Recusa um slot sem sensor ativo. Para um slot vazio o aparelho responde 200 e não muda nada, e o SDK não tem
     * como saber: a leitura é nova (o sensor pode ter sido ativado ou removido desde a última sincronização).
     */
    static void requireActiveSensor(List<SimutSensor> sensors, int slot) {
        for (SimutSensor sensor : sensors) {
            if (sensor.slot() == slot) {
                if (sensor.active()) {
                    return;
                }
                break;
            }
        }
        throw new IllegalArgumentException("O slot " + slot + " não tem sensor ativo, e o aparelho ignora em silêncio "
            + "alarmes de um slot vazio. Escolha um slot que apareça na lista de sensores do painel.");
    }

    private static long elapsedMs(long startNano) {
        return Math.max(0L, (System.nanoTime() - startNano) / 1_000_000L);
    }

    private static void sleepMs(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /**
     * Parser e serializador JSON RFC 8259 mínimo e sem dependências externas.
     * Emite UTF-8 direto (sem escapes {@code &#92;uXXXX}) para strings legíveis.
     */
    static final class LabJson {
        private final String src;
        private int pos;
        /** Aninhamento atual de arrays/objetos; passar de {@link SimutLabServer#MAX_JSON_DEPTH} é erro. */
        private int depth;

        private LabJson(String src) {
            this.src = src;
        }

        static Object parse(String json) {
            if (json == null) {
                throw new IllegalArgumentException("JSON nulo");
            }
            LabJson p = new LabJson(json);
            p.skipWs();
            Object val = p.readValue();
            p.skipWs();
            if (p.pos != p.src.length()) {
                throw new IllegalArgumentException("JSON inválido na posição " + p.pos);
            }
            return val;
        }

        private Object readValue() {
            skipWs();
            if (pos >= src.length()) {
                throw new IllegalArgumentException("Fim inesperado do JSON");
            }
            char c = src.charAt(pos);
            return switch (c) {
                case '{' -> readObject();
                case '[' -> readArray();
                case '"' -> readString();
                case 't', 'f' -> readBoolean();
                case 'n' -> readNull();
                default -> {
                    if (c == '-' || (c >= '0' && c <= '9')) {
                        yield readNumber();
                    }
                    throw new IllegalArgumentException("Caractere inesperado no JSON: '" + c + "' em " + pos);
                }
            };
        }

        private void enterContainer() {
            if (++depth > MAX_JSON_DEPTH) {
                throw new IllegalArgumentException(
                    "JSON excede a profundidade máxima de " + MAX_JSON_DEPTH + " níveis (posição " + pos + ")");
            }
        }

        private Map<String, Object> readObject() {
            enterContainer();
            try {
                return readObjectBody();
            } finally {
                depth--;
            }
        }

        private Map<String, Object> readObjectBody() {
            expect('{');
            Map<String, Object> map = new LinkedHashMap<>();
            skipWs();
            if (peek('}')) {
                pos++;
                return map;
            }
            while (true) {
                skipWs();
                String key = readString();
                skipWs();
                expect(':');
                Object val = readValue();
                map.put(key, val);
                skipWs();
                if (peek('}')) {
                    pos++;
                    return map;
                }
                expect(',');
            }
        }

        private List<Object> readArray() {
            enterContainer();
            try {
                return readArrayBody();
            } finally {
                depth--;
            }
        }

        private List<Object> readArrayBody() {
            expect('[');
            List<Object> list = new ArrayList<>();
            skipWs();
            if (peek(']')) {
                pos++;
                return list;
            }
            while (true) {
                list.add(readValue());
                skipWs();
                if (peek(']')) {
                    pos++;
                    return list;
                }
                expect(',');
            }
        }

        private String readString() {
            expect('"');
            StringBuilder sb = new StringBuilder();
            while (pos < src.length()) {
                char c = src.charAt(pos++);
                if (c == '"') {
                    return sb.toString();
                }
                if (c == '\\') {
                    if (pos >= src.length()) {
                        throw new IllegalArgumentException("Escape incompleto");
                    }
                    char esc = src.charAt(pos++);
                    switch (esc) {
                        case '"', '\\', '/' -> sb.append(esc);
                        case 'b' -> sb.append('\b');
                        case 'f' -> sb.append('\f');
                        case 'n' -> sb.append('\n');
                        case 'r' -> sb.append('\r');
                        case 't' -> sb.append('\t');
                        case 'u' -> {
                            char code = (char) readHex4();
                            if (Character.isHighSurrogate(code)) {
                                // Substitutos isolados não podem ser gravados em UTF-8 no db_state.json (Files.writeString falha).
                                if (pos + 2 > src.length() || src.charAt(pos) != '\\' || src.charAt(pos + 1) != 'u') {
                                    throw new IllegalArgumentException(
                                        "Escape \\uXXXX de substituto (surrogate) sem par em " + (pos - 6));
                                }
                                pos += 2;
                                char low = (char) readHex4();
                                if (!Character.isLowSurrogate(low)) {
                                    throw new IllegalArgumentException(
                                        "Escape \\uXXXX de substituto (surrogate) sem par em " + (pos - 6));
                                }
                                sb.append(code).append(low);
                            } else if (Character.isLowSurrogate(code)) {
                                throw new IllegalArgumentException(
                                    "Escape \\uXXXX de substituto (surrogate) sem par em " + (pos - 6));
                            } else {
                                sb.append(code);
                            }
                        }
                        default -> throw new IllegalArgumentException("Escape inválido: \\" + esc);
                    }
                } else if (c < 0x20) {
                    // RFC 8259, seção 7: de U+0000 a U+001F só dentro de um escape (como o de quebra de linha ou de tabulação), nunca crus.
                    throw new IllegalArgumentException("Caractere de controle sem escape em string JSON, em " + (pos - 1)
                        + ": escreva-o como \\n, \\t ou \\u00XX");
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("String JSON não fechada");
        }

        private int readHex4() {
            if (pos + 4 > src.length()) {
                throw new IllegalArgumentException("Escape \\uXXXX incompleto");
            }
            // Exatamente 4 dígitos hexadecimais: Integer.parseInt aceitaria um sinal ("\\u+041", "\\u-001").
            int code = 0;
            for (int k = 0; k < 4; k++) {
                char h = src.charAt(pos + k);
                int digit = (h >= '0' && h <= '9') ? h - '0'
                    : (h >= 'a' && h <= 'f') ? h - 'a' + 10
                    : (h >= 'A' && h <= 'F') ? h - 'A' + 10
                    : -1;
                if (digit < 0) {
                    throw new IllegalArgumentException("Escape \\uXXXX inválido em " + (pos - 2)
                        + ": são exatamente 4 dígitos hexadecimais (0-9, A-F)");
                }
                code = (code << 4) | digit;
            }
            pos += 4;
            return code;
        }

        private Boolean readBoolean() {
            if (src.startsWith("true", pos)) {
                pos += 4;
                return Boolean.TRUE;
            }
            if (src.startsWith("false", pos)) {
                pos += 5;
                return Boolean.FALSE;
            }
            throw new IllegalArgumentException("Booleano inválido em " + pos);
        }

        private Object readNull() {
            if (src.startsWith("null", pos)) {
                pos += 4;
                return null;
            }
            throw new IllegalArgumentException("Literal null inválido em " + pos);
        }

        /**
         * Número na gramática do RFC 8259: {@code -? (0 | [1-9][0-9]*) (. [0-9]+)? ([eE] [+-]? [0-9]+)?}, só dígitos
         * ASCII. {@code Character.isDigit} aceitaria dígitos de outros alfabetos, e a leitura frouxa deixava passar
         * {@code 007}, {@code 1.} e {@code -.5}, que não são JSON.
         */
        private Number readNumber() {
            int start = pos;
            boolean isFloat = false;
            if (peek('-')) {
                pos++;
            }
            if (peek('0')) {
                pos++;
                if (pos < src.length() && isAsciiDigit(src.charAt(pos))) {
                    throw new IllegalArgumentException("Número JSON com zero à esquerda em " + start);
                }
            } else if (skipDigits() == 0) {
                throw new IllegalArgumentException("Número JSON inválido em " + start + ": faltam dígitos");
            }
            if (peek('.')) {
                isFloat = true;
                pos++;
                if (skipDigits() == 0) {
                    throw new IllegalArgumentException("Número JSON inválido em " + start + ": faltam dígitos depois do ponto");
                }
            }
            if (peek('e') || peek('E')) {
                isFloat = true;
                pos++;
                if (peek('+') || peek('-')) {
                    pos++;
                }
                if (skipDigits() == 0) {
                    throw new IllegalArgumentException("Número JSON inválido em " + start + ": faltam dígitos no expoente");
                }
            }
            String num = src.substring(start, pos);
            if (isFloat) {
                double d = Double.parseDouble(num);
                if (!Double.isFinite(d)) {
                    // 1e999 vira Infinity; JSON não tem esse valor e o SDK não pode recebê-lo.
                    throw new IllegalArgumentException("Número fora do intervalo em " + start);
                }
                return d;
            }
            long l;
            try {
                l = Long.parseLong(num);
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException("Número inteiro fora do intervalo de 64 bits em " + start);
            }
            if (l >= Integer.MIN_VALUE && l <= Integer.MAX_VALUE) {
                return (int) l;
            }
            return l;
        }

        private static boolean isAsciiDigit(char c) {
            return c >= '0' && c <= '9';
        }

        /** Avança sobre dígitos ASCII e devolve quantos eram. */
        private int skipDigits() {
            int from = pos;
            while (pos < src.length() && isAsciiDigit(src.charAt(pos))) {
                pos++;
            }
            return pos - from;
        }

        private void skipWs() {
            while (pos < src.length()) {
                char c = src.charAt(pos);
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                    pos++;
                } else {
                    break;
                }
            }
        }

        private boolean peek(char c) {
            return pos < src.length() && src.charAt(pos) == c;
        }

        private void expect(char expected) {
            if (pos >= src.length() || src.charAt(pos) != expected) {
                throw new IllegalArgumentException("Esperado '" + expected + "' em " + pos);
            }
            pos++;
        }

        static String stringify(Object value) {
            StringBuilder sb = new StringBuilder();
            writeValue(sb, value, false, 0);
            return sb.toString();
        }

        static String stringifyPretty(Object value) {
            StringBuilder sb = new StringBuilder();
            writeValue(sb, value, true, 0);
            return sb.toString();
        }

        private static void writeValue(StringBuilder sb, Object value, boolean pretty, int indent) {
            if (value == null || isNonFinite(value)) {
                // NaN e Infinity não existem em JSON: viram null para a resposta e o db_state.json continuarem válidos.
                sb.append("null");
            } else if (value instanceof Boolean || value instanceof Number) {
                sb.append(value);
            } else if (value instanceof String s) {
                writeString(sb, s);
            } else if (value instanceof Map<?, ?> map) {
                sb.append('{');
                boolean first = true;
                for (Map.Entry<?, ?> e : map.entrySet()) {
                    if (!first) {
                        sb.append(',');
                    }
                    first = false;
                    if (pretty) {
                        sb.append('\n').append("  ".repeat(indent + 1));
                    }
                    writeString(sb, String.valueOf(e.getKey()));
                    sb.append(pretty ? ": " : ":");
                    writeValue(sb, e.getValue(), pretty, indent + 1);
                }
                if (pretty && !map.isEmpty()) {
                    sb.append('\n').append("  ".repeat(indent));
                }
                sb.append('}');
            } else if (value instanceof List<?> list) {
                sb.append('[');
                boolean first = true;
                for (Object item : list) {
                    if (!first) {
                        sb.append(',');
                    }
                    first = false;
                    if (pretty) {
                        sb.append('\n').append("  ".repeat(indent + 1));
                    }
                    writeValue(sb, item, pretty, indent + 1);
                }
                if (pretty && !list.isEmpty()) {
                    sb.append('\n').append("  ".repeat(indent));
                }
                sb.append(']');
            } else {
                writeString(sb, String.valueOf(value));
            }
        }

        private static boolean isNonFinite(Object value) {
            return (value instanceof Double d && !Double.isFinite(d)) || (value instanceof Float f && !Float.isFinite(f));
        }

        private static void writeString(StringBuilder sb, String s) {
            sb.append('"');
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                switch (c) {
                    case '"' -> sb.append("\\\"");
                    case '\\' -> sb.append("\\\\");
                    case '\b' -> sb.append("\\b");
                    case '\f' -> sb.append("\\f");
                    case '\n' -> sb.append("\\n");
                    case '\r' -> sb.append("\\r");
                    case '\t' -> sb.append("\\t");
                    default -> {
                        if (c < 0x20) {
                            sb.append(String.format("\\u%04x", (int) c));
                        } else {
                            sb.append(c);
                        }
                    }
                }
            }
            sb.append('"');
        }
    }
}
