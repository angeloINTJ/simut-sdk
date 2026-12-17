package io.github.angelointj.simut;

import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.SimutConfig;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;
import java.util.function.Predicate;

/**
 * Application-scoped registry of {@link SimutClient} instances keyed by device UID
 * ({@code X-SIMUT-Uid}). Designed to be initialized once per Tomcat 11 context
 * and closed cleanly on undeploy/shutdown.
 *
 * <p>Shares a single {@link HttpClient} instance across all registered devices so
 * hundreds or thousands of devices only require one {@code SelectorManager} thread.
 */
public final class SimutClientRegistry implements AutoCloseable {
    /** For {@link #drop}: whichever entry is in flight. */
    private static final Predicate<Sync> ANY_ENTRY = entry -> true;

    private final ConcurrentHashMap<String, SimutClient> clients = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, Sync> inFlightSyncs = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, Long> lastSyncNanos = new ConcurrentHashMap<>();
    private final ExecutorService executor;
    private final boolean ownsExecutor;
    private final HttpClient sharedHttpClient;
    /** Whether {@link #sharedHttpClient} was created here, and so is closed by {@link #close()}. */
    private final boolean ownsHttpClient;
    /** Set by {@link #close()}: the registry registers nothing more, and its HttpClient may be closed already. */
    private volatile boolean closed;
    private volatile Duration syncCooldown;

    /**
     * One collection of a device's state, running or queued: the client it reads, the CRC that asked for it, the
     * callback it delivers to and the future its callers share. A running collection can have ONE follow-up queued
     * behind it ({@link #next}), which takes its place in {@code inFlightSyncs} when it ends.
     *
     * <p>{@code crc}, {@code onUpdated} and {@code next} change only inside {@code inFlightSyncs.compute} while the
     * entry is in the map, so a call that joins, a collection that ends and a {@code remove()}/{@code register()}
     * that drops the entry (a {@code computeIfPresent} on the same entry) never see each other half way.
     * {@code client} also says whose entry it is: {@code register()} drops the entries of the client it replaces, and
     * only those.
     */
    private static final class Sync {
        final SimutClient client;
        final CompletableFuture<Boolean> future = new CompletableFuture<>();
        String crc;
        Consumer<DeviceSnapshot> onUpdated;
        Sync next;

        Sync(SimutClient client, String crc, Consumer<DeviceSnapshot> onUpdated) {
            this.client = client;
            this.crc = crc;
            this.onUpdated = onUpdated;
        }
    }

    /**
     * Creates a registry with its own daemon thread pool and its own shared {@link HttpClient}, and no sync cooldown.
     * {@link #close()} shuts that pool down and, on Java 21 and newer, closes that client.
     */
    public SimutClientRegistry() {
        this(Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "simut-sdk-worker");
            t.setDaemon(true);
            return t;
        }), true, defaultHttpClient(), true, Duration.ZERO);
    }

    /**
     * Allows Java 21 / Tomcat 11 callers to supply {@code Executors.newVirtualThreadPerTaskExecutor()}.
     *
     * @param executor runs the synchronizations; it stays the caller's to shut down, while the registry creates and
     *     closes its own {@link HttpClient}; must not be {@code null}
     */
    public SimutClientRegistry(ExecutorService executor) {
        this(executor, false, defaultHttpClient(), true, Duration.ZERO);
    }

    /**
     * Allows callers to supply both a custom {@link ExecutorService} (such as Java 21 virtual threads)
     * and a custom shared {@link HttpClient} (for example, with a custom {@code SSLContext}).
     *
     * @param executor runs the synchronizations; it stays the caller's, and {@link #close()} does not shut it
     *     down; must not be {@code null}
     * @param httpClient the client every device shares; it stays the caller's, and {@link #close()} leaves it
     *     open; must not be {@code null}
     * @throws IllegalArgumentException if {@code httpClient} follows redirects, since a redirect would carry the
     *     password hash to another host
     */
    public SimutClientRegistry(ExecutorService executor, HttpClient httpClient) {
        this(executor, false, SimutClient.refuseRedirects(httpClient), false, Duration.ZERO);
    }

    /**
     * Allows callers to supply a custom {@link ExecutorService}, shared {@link HttpClient},
     * and a minimum per-UID {@code syncCooldown} to mitigate unauthenticated webhook amplification.
     *
     * @param executor runs the synchronizations; it stays the caller's, and {@link #close()} does not shut it
     *     down; must not be {@code null}
     * @param httpClient the client every device shares; it stays the caller's, and {@link #close()} leaves it
     *     open; must not be {@code null}
     * @param syncCooldown the minimum time between two synchronizations of a UID; {@code null} or zero means none
     * @throws IllegalArgumentException if {@code httpClient} follows redirects or {@code syncCooldown} is negative
     */
    public SimutClientRegistry(ExecutorService executor, HttpClient httpClient, Duration syncCooldown) {
        this(executor, false, SimutClient.refuseRedirects(httpClient), false, syncCooldown);
    }

    private SimutClientRegistry(
        ExecutorService executor,
        boolean ownsExecutor,
        HttpClient sharedHttpClient,
        boolean ownsHttpClient,
        Duration syncCooldown
    ) {
        this.executor = Objects.requireNonNull(executor, "executor is required");
        this.ownsExecutor = ownsExecutor;
        this.sharedHttpClient = Objects.requireNonNull(sharedHttpClient, "httpClient is required");
        this.ownsHttpClient = ownsHttpClient;
        this.syncCooldown = normalizeCooldown(syncCooldown);
    }

    private static Duration normalizeCooldown(Duration cooldown) {
        if (cooldown == null) {
            return Duration.ZERO;
        }
        if (cooldown.isNegative()) {
            throw new IllegalArgumentException("syncCooldown cannot be negative: " + cooldown);
        }
        return cooldown;
    }

    /**
     * Returns the minimum time between two synchronizations of the same UID.
     *
     * @return the cooldown; zero means none
     */
    public Duration getSyncCooldown() {
        return syncCooldown;
    }

    /**
     * Changes the minimum time between two synchronizations of the same UID; see {@link #syncIfConfigChangedAsync}.
     *
     * @param cooldown the new cooldown; {@code null} or zero means none
     * @throws IllegalArgumentException if {@code cooldown} is negative
     */
    public void setSyncCooldown(Duration cooldown) {
        this.syncCooldown = normalizeCooldown(cooldown);
    }

    private static HttpClient defaultHttpClient() {
        return HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(10))
            .build();
    }

    /**
     * Returns the {@link HttpClient} that every client of this registry shares.
     *
     * @return the shared client: the one given to the constructor, or else the one the registry created
     */
    public HttpClient getHttpClient() {
        return sharedHttpClient;
    }

    /**
     * Creates the client for {@code uid} on the shared {@link HttpClient}, replacing (and closing) a previous one.
     *
     * <p>{@code uid} is the device's serial, the value of {@code X-SIMUT-Uid} and of {@code sys.uid} (16 hex digits on a
     * real board). The client checks it against the {@code serial} that {@code /api/login_init} announces and refuses
     * to send the password hash to a board that says another one (letter case aside): an address that moved to another
     * board fails with {@link SimutException} instead of mixing two devices. A device that announces no serial is not
     * checked.
     *
     * @param uid the device's serial, as it arrives in {@code X-SIMUT-Uid}
     * @param config how to reach the device and with which service account
     * @return the new client, already in the registry
     * @throws IllegalStateException if the registry was closed: its HttpClient may be closed, and so would the client
     */
    public SimutClient register(String uid, SimutConfig config) {
        Objects.requireNonNull(uid, "uid is required");
        Objects.requireNonNull(config, "config is required");
        SimutClient client = new SimutClient(config, sharedHttpClient);
        client.expectSerial(uid);
        SimutClient previous = clients.put(uid, client);
        // Checked after the put, so that a close() running at the same time cannot miss the new client: either its
        // pass over the clients sees it, or this check does. A client of a closed registry could never work (its
        // HttpClient may be closed) and nobody would close it.
        if (closed) {
            clients.remove(uid, client);
            client.close();
            if (previous != null) {
                previous.close();
            }
            throw new IllegalStateException("SimutClientRegistry is closed: create a new registry");
        }
        if (previous != null) {
            // The replaced client's in-flight sync and cooldown stamp describe the old device address: they must
            // neither be shared with nor throttle the new client. A follow-up queued behind the dropped entry fails: it
            // was asked of a client that is gone.
            // The entry is looked up AFTER the swap, and only one that belongs to the old client goes, in one atomic
            // step. Read before the swap, it was out of date when a collection ended in between: its follow-up had
            // taken the entry's place, so the drop removed nothing and the follow-up stayed in flight for the new
            // client, running (or failing as "closed") against the old one. Testing the owner keeps what a concurrent
            // call already created for the new client, which the read before the swap was there to protect.
            drop(uid, entry -> entry.client == previous, new SimutException(
                "SIMUT client for UID " + uid + " was replaced before the queued synchronization could start"));
            lastSyncNanos.remove(uid);
            previous.close();
        }
        return client;
    }

    /**
     * Returns the client registered for a device.
     *
     * @param uid the device's serial, as passed to {@link #register(String, SimutConfig)}
     * @return the client registered for {@code uid}
     * @throws SimutException if no client is registered for {@code uid}
     */
    public SimutClient get(String uid) {
        SimutClient client = clients.get(uid);
        if (client == null) {
            throw new SimutException("No SIMUT client registered for UID: " + SimutClient.excerpt(uid));
        }
        return client;
    }

    /**
     * Removes the client registered for a device, if there is one, and closes it: it logs out of the device.
     * A follow-up synchronization still queued for {@code uid} fails with {@link SimutException}.
     *
     * @param uid the device's serial, as passed to {@link #register(String, SimutConfig)}
     */
    public void remove(String uid) {
        // The client goes first: a sync finishing in between finds it gone and leaves no stamp behind.
        SimutClient removed = clients.remove(uid);
        drop(uid, ANY_ENTRY, new SimutException(
            "SIMUT client for UID " + uid + " was removed before the queued synchronization could start"));
        lastSyncNanos.remove(uid);
        if (removed != null) {
            removed.close();
        }
    }

    /**
     * Triggers an asynchronous {@link SimutClient#fetchSnapshot()} when {@code X-SIMUT-Cfg}
     * changes on incoming telemetry/alarm-line POSTs, keeping server state equalized with the display.
     *
     * <p>For one {@code uid} at most one collection runs, and at most one more waits behind it:
     * <ul>
     *   <li>A call that carries the CRC which started the running collection (or the CRC of the one waiting) shares
     *       that collection's {@link CompletableFuture}: the device is read after that change.</li>
     *   <li>A call that carries another CRC cannot share it: the running collection may have read the device before
     *       the change this CRC announces, and would deliver an older state under the newer CRC. It queues ONE
     *       follow-up collection, which starts when the running one has ended (after its {@code onUpdated} has
     *       returned), and returns the future of that follow-up. Calls that arrive meanwhile with other CRCs join the
     *       same follow-up, which keeps the most recent CRC and the {@code onUpdated} of the most recent call.</li>
     * </ul>
     * Only the {@code onUpdated} of the call that started a collection runs for it; the other callers of a shared
     * future get its result and no callback. A follow-up is not held back by the {@linkplain #setSyncCooldown cooldown}
     * (it was accepted while the first collection was running) and is the only extra collection a burst of calls can
     * cause. If {@link #remove(String)}, {@link #register(String, SimutConfig)} for the same {@code uid} or
     * {@link #close()} drops the client before the follow-up starts, its future fails with {@link SimutException}.
     *
     * <p>{@code false} means "nothing was fetched": either the CRC matched, or the per-UID
     * {@linkplain #setSyncCooldown(Duration) cooldown} suppressed the fetch. In both cases keep
     * {@code lastKnownCfgCrc} as it is: storing {@code incomingCfgCrc} as known after a suppressed
     * fetch would make every later POST look equalized and lose the update.
     *
     * <p>When it ran, store as known the CRC of the snapshot that {@code onUpdated} received,
     * {@code snapshot.status().cfgCrc()}, and not {@code incomingCfgCrc}: the snapshot is what was read from the
     * device, and the header that triggered the call can differ from it (the display changed again, or the device
     * restarted, between the POST and the read), so storing the header would hide or repeat that change.
     *
     * @param uid the device's serial, as passed to {@link #register(String, SimutConfig)}
     * @param incomingCfgCrc the {@code X-SIMUT-Cfg} CRC of the incoming request; {@code null} fetches nothing
     * @param lastKnownCfgCrc the CRC the server holds as known, compared ignoring case; {@code null} if it has none
     * @param onUpdated receives the snapshot on a thread of the executor, only for the call that starts a collection
     *     or the latest one that queues the follow-up; must not be {@code null}
     * @return future resolving to {@code true} if synchronization ran, {@code false} if nothing was fetched
     *         ({@code incomingCfgCrc} is {@code null}, matches {@code lastKnownCfgCrc}, or cooldown is active);
     *         failing with {@link SimutException} when {@code incomingCfgCrc} differs and no client is registered for {@code uid}.
     */
    public CompletableFuture<Boolean> syncIfConfigChangedAsync(
        String uid,
        String incomingCfgCrc,
        String lastKnownCfgCrc,
        Consumer<DeviceSnapshot> onUpdated
    ) {
        Objects.requireNonNull(onUpdated, "onUpdated is required");
        if (incomingCfgCrc == null || incomingCfgCrc.equalsIgnoreCase(lastKnownCfgCrc)) {
            return CompletableFuture.completedFuture(false);
        }
        SimutClient client = uid == null ? null : clients.get(uid);
        if (client == null) {
            return CompletableFuture.failedFuture(new SimutException("No SIMUT client registered for UID: " + SimutClient.excerpt(uid)));
        }
        long cooldownNanos = SimutClient.saturatedNanos(this.syncCooldown);
        if (cooldownNanos > 0) {
            Long last = lastSyncNanos.get(uid);
            if (last != null && (System.nanoTime() - last) < cooldownNanos) {
                return CompletableFuture.completedFuture(false);
            }
        }
        // One atomic decision per uid: start a collection, share the one in flight, or queue the follow-up.
        AtomicReference<Sync> toStart = new AtomicReference<>();
        AtomicReference<CompletableFuture<Boolean>> answer = new AtomicReference<>();
        inFlightSyncs.compute(uid, (key, running) -> {
            if (running == null) {
                Sync fresh = new Sync(client, incomingCfgCrc, onUpdated);
                toStart.set(fresh);
                answer.set(fresh.future);
                return fresh;
            }
            Sync newest = running.next != null ? running.next : running;
            if (newest.crc.equalsIgnoreCase(incomingCfgCrc)) {
                answer.set(newest.future);
            } else if (running.next != null) {
                running.next.crc = incomingCfgCrc;
                running.next.onUpdated = onUpdated;
                answer.set(running.next.future);
            } else {
                running.next = new Sync(client, incomingCfgCrc, onUpdated);
                answer.set(running.next.future);
            }
            return running;
        });
        // Outside compute(): an executor may run the task on this very thread, and the task calls compute() too.
        Sync fresh = toStart.get();
        if (fresh != null) {
            start(uid, fresh);
        }
        return answer.get();
    }

    private void start(String uid, Sync sync) {
        try {
            executor.execute(() -> run(uid, sync));
        } catch (Throwable rejected) {
            // The executor refused the task (shut down, saturated): nothing will ever run it, nor what waits behind it.
            drop(uid, entry -> entry == sync, rejected);
            sync.future.completeExceptionally(rejected);
        }
    }

    private void run(String uid, Sync sync) {
        Throwable failure = null;
        try {
            DeviceSnapshot snapshot = sync.client.fetchSnapshot();
            sync.onUpdated.accept(snapshot);
        } catch (Throwable t) {
            failure = t;
        }
        // Bookkeeping BEFORE completing: dependents attached with thenRun/whenComplete run inside complete() on this
        // thread, and a dependent that calls syncIfConfigChangedAsync again must neither get this finished future back
        // as "in flight" nor miss the cooldown stamp.
        // Only for the client still registered, checked and stamped atomically (computeIfPresent holds the
        // entry): after remove()/register() a late stamp from the old client would throttle the new one.
        clients.computeIfPresent(uid, (key, current) -> {
            if (current == sync.client) {
                lastSyncNanos.put(key, System.nanoTime());
            }
            return current;
        });
        // The queued follow-up, if there is one, takes this collection's place in the same atomic step, so a call that
        // arrives now sees it as the one in flight. If remove()/register()/close() dropped this entry, the follow-up
        // was failed there and nothing is left to take over.
        AtomicReference<Sync> successor = new AtomicReference<>();
        inFlightSyncs.compute(uid, (key, current) -> {
            if (current != sync) {
                return current;
            }
            successor.set(current.next);
            return current.next;
        });
        if (failure == null) {
            sync.future.complete(true);
        } else {
            sync.future.completeExceptionally(failure);
        }
        // After completing: what is attached to this future runs before the next collection reads the device.
        Sync next = successor.get();
        if (next != null) {
            start(uid, next);
        }
    }

    /**
     * Removes the in-flight entry of {@code uid} if {@code which} accepts it, and fails the follow-up queued behind it
     * with {@code reason}. The running collection itself is left to finish: it holds a client that is being closed and
     * ends on its own. The test and the removal are one atomic step on the entry, the same one a collection that ends
     * uses to hand its place to its follow-up: the entry {@code which} sees is the entry that goes. After the removal
     * nobody else changes it, so reading {@code next} here is safe.
     */
    private void drop(String uid, Predicate<Sync> which, Throwable reason) {
        AtomicReference<Sync> dropped = new AtomicReference<>();
        inFlightSyncs.computeIfPresent(uid, (key, current) -> {
            if (!which.test(current)) {
                return current;
            }
            dropped.set(current);
            return null;
        });
        Sync gone = dropped.get();
        if (gone != null && gone.next != null) {
            gone.next.future.completeExceptionally(reason);
        }
    }

    /**
     * Closes the clients in parallel and waits for them at most {@link SimutClient#LOGOUT_TIMEOUT} plus a margin,
     * whatever their number. One at a time, each device that went off the network while holding a session cost a whole
     * logout timeout: 50 such devices made close() take 500 s with the default 10 s timeout, and 1000 healthy devices at
     * 50 ms each took 51 s (measured 2026-12-10), past systemd's default 90 s stop limit for a few dozen dead devices.
     * A logout still running at the end is left to finish or fail on its own: the device drops the session by itself.
     */
    private static void closeAll(List<SimutClient> all) {
        if (all.isEmpty()) return;
        ExecutorService closers = Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "simut-sdk-close");
            t.setDaemon(true);
            return t;
        });
        try {
            List<Future<?>> pending = new ArrayList<>(all.size());
            for (SimutClient client : all) {
                pending.add(closers.submit(() -> {
                    try {
                        client.close();
                    } catch (RuntimeException ignored) {
                        // Best effort, as before: one client that fails to close does not keep the others open.
                    }
                }));
            }
            long budget = SimutClient.saturatedNanos(SimutClient.LOGOUT_TIMEOUT.plus(CLOSE_MARGIN));
            long start = System.nanoTime();
            for (Future<?> f : pending) {
                long left = budget - (System.nanoTime() - start);
                if (left <= 0) break;
                try {
                    f.get(left, TimeUnit.NANOSECONDS);
                } catch (ExecutionException | TimeoutException e) {
                    // A close that failed or is still waiting: the others are not held back by it.
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
        } finally {
            closers.shutdown(); // not shutdownNow(): an interrupt would cancel logouts that are still on their way
        }
    }

    /** What {@link #closeAll} allows beyond one logout timeout: a call holding a device lock may finish its exchange. */
    private static final Duration CLOSE_MARGIN = Duration.ofSeconds(2);

    /**
     * Fails the queued synchronizations, closes every registered client (each logs out of its device) and shuts down
     * the executor if the registry created it. On Java 21 and newer it then closes the {@link HttpClient} the registry
     * created, after the logouts, so that its selector thread does not outlive a Tomcat undeploy. An executor or an
     * {@code HttpClient} passed to a constructor stays open: it belongs to the caller, who shuts it down. A closed
     * registry is not reused: {@link #register(String, SimutConfig)} then throws {@link IllegalStateException}.
     */
    @Override
    public void close() {
        closed = true;
        for (String uid : new ArrayList<>(inFlightSyncs.keySet())) {
            drop(uid, ANY_ENTRY, new SimutException("SimutClientRegistry was closed before the queued synchronization could start"));
        }
        lastSyncNanos.clear();
        List<SimutClient> all = new ArrayList<>(clients.values());
        clients.clear();
        closeAll(all);
        if (ownsExecutor) {
            executor.shutdown();
        }
        if (ownsHttpClient) {
            // closeAll() waited its budget: a logout still on its way is abandoned (shutdownNow) rather than awaited
            // (HttpClient.close() waits for every exchange in flight), so close() stays within that budget.
            SimutClient.abortOwnedHttpClient(sharedHttpClient);
        }
    }

    /** Package-private for lifecycle tests verifying that a registry-owned executor is shut down on {@link #close()}. */
    boolean isExecutorShutdown() {
        return executor.isShutdown();
    }
}
