package io.github.angelointj.simut.model;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

/**
 * State of a shared diagnostic capture on firmware v3.3.0-pro or later.
 *
 * @param channel diagnostic stream
 * @param active whether the device is capturing
 * @param level minimum syslog level, null for other streams
 * @param next next sequence number to assign, not the last delivered sequence
 * @param dropped number of entries evicted from the buffer
 * @param items entries after the requested cursor, empty for control replies
 * @param summary full capture totals for active memory or flash polls, otherwise null
 */
public record TerminalSnapshot(Channel channel, boolean active, Integer level, long next, long dropped,
                               List<Entry> items, Summary summary) {
    /** A stream or control reply without monitor data. */
    public TerminalSnapshot(Channel channel, boolean active, Integer level, long next, long dropped, List<Entry> items) {
        this(channel, active, level, next, dropped, items, null);
    }

    /** Take an immutable copy of the entries. */
    public TerminalSnapshot {
        items = List.copyOf(items);
    }

    /** Diagnostic streams shared by the device's sessions. */
    public enum Channel { SYSLOG, TEL, MEM, FLASH }

    /** Starting resets the sequence. Clearing keeps it. LEVEL applies only to syslog. */
    public enum Operation { START, STOP, CLEAR, LEVEL }

    /** Only the sequence number and the stream type are safe to log by default. */
    public sealed interface Entry permits Syslog, Telemetry, Memory, Flash {
        /** @return sequence number to pass as the next poll's exclusive cursor */
        long seq();
    }

    /** Audit entry with its numeric severity and RFC 5424 line. */
    public record Syslog(long seq, int level, String line) implements Entry {
        @Override public String toString() { return "Syslog[seq=" + seq + ", level=" + level + "]"; }
    }

    /** Geometry and totals since start or clear, independent of the poll cursor (v3.3.1-pro+). */
    public sealed interface Summary permits MemorySummary, FlashSummary { }

    /** Heap high-water marks. Fragmentation is in tenths of a percent. */
    public record MemorySummary(long sramBytes, long staticBytes, long heapBytes, long peakUsedBytes,
                                long minLargestBlockBytes, int maxFragmentationTenths, long failures,
                                int peakTag, int peakCore) implements Summary { }

    /** Memory usage and allocator counters for a sampling interval. */
    public record Memory(long seq, long uptimeMs, long usedBytes, long peakUsedBytes, long largestBlockBytes,
                         int freeChunks, long trappedFreeBytes, long maxAllocationBytes, int allocations,
                         int frees, int failures, int peakTag, int peakCore) implements Entry { }

    /** Flash activity and longest IRQ-off interval. Operation codes are 0 (none), 1 (erase) and 2 (program). */
    public record FlashMetrics(long erases, long programs, long erasedBytes, long programmedBytes,
                               long maxMicros, long overOneMs, long core1Exposed, int maxModule,
                               int maxOperation, long maxOffset) { }

    /** Flash totals and sparse LittleFS sector erase counts, indexed relative to the filesystem. */
    public record FlashSummary(long filesystemOffset, long filesystemBytes, FlashMetrics totals,
                               Map<Integer, Integer> sectorErases) implements Summary {
        /** Copy the sector map so callers cannot change a snapshot. */
        public FlashSummary { sectorErases = Map.copyOf(sectorErases); }
    }

    /** Flash activity for one sampling interval. */
    public record Flash(long seq, long uptimeMs, long totalMicros, FlashMetrics metrics) implements Entry { }

    /** Optional HTTP context and stage durations, available from v3.3.1-pro. */
    public record HttpTrace(int context, long dnsMs, long tcpMs, long tlsMs, long httpMs) { }

    /** Outgoing transmission. The preview may be shorter than the original payload. */
    public record Telemetry(long seq, long epoch, long uptime, String line, String transport,
                            boolean ok, int status, long latencyMs, long payloadBytes,
                            String target, String headers, String payload, HttpTrace trace) implements Entry {
        /** Older firmware and transmissions without HTTP diagnostics omit the trace. */
        public Telemetry(long seq, long epoch, long uptime, String line, String transport, boolean ok, int status,
                         long latencyMs, long payloadBytes, String target, String headers, String payload) {
            this(seq, epoch, uptime, line, transport, ok, status, latencyMs, payloadBytes, target, headers, payload, null);
        }

        /** @return whether the device supplied fewer UTF-8 bytes than it sent */
        public boolean truncated() {
            return payload.getBytes(StandardCharsets.UTF_8).length < payloadBytes;
        }

        @Override public String toString() { return "Telemetry[seq=" + seq + ", status=" + status + "]"; }
    }
}
