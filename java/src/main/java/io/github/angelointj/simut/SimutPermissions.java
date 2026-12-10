package io.github.angelointj.simut;

import java.util.ArrayList;
import java.util.List;

/**
 * Bitmask constants and helpers for SIMUT user permissions.
 */
public final class SimutPermissions {
    public static final int DASHBOARD = 0x0001;
    public static final int HISTORY = 0x0002;
    public static final int LOGS = 0x0004;
    public static final int SYS_CONFIG = 0x0008;
    public static final int NET_CONFIG = 0x0010;
    public static final int FILE_READ = 0x0020;
    public static final int FILE_UPLOAD = 0x0040;
    public static final int FILE_DELETE = 0x0080;
    public static final int USER_MGR = 0x0100;
    public static final int CALIB = 0x0200;
    public static final int ALARM_LIMITS = 0x0400;
    public static final int ALARM_BLOCK = 0x0800;
    public static final int MAINT = 0x1000;

    public static final int ALL_BITS = 0x1FFF;
    public static final int FULL_ADMIN = 0xFFFF;

    /** Recommended service-account mask (7433) able to manage users, panel roles, sensors, and alarms. */
    public static final int RECOMMENDED_SERVICE_ACCOUNT =
        DASHBOARD | SYS_CONFIG | USER_MGR | ALARM_LIMITS | ALARM_BLOCK | MAINT;

    /** Service-account mask including {@link #CALIB} (7945 / 0x1F09) for live sensor renames via {@code /api/calib}. */
    public static final int SERVICE_ACCOUNT_WITH_CALIB = RECOMMENDED_SERVICE_ACCOUNT | CALIB;

    /** Panel operator able to block alarms and open maintenance windows (6144). */
    public static final int PANEL_OPERATOR = ALARM_BLOCK | MAINT;

    /** Panel operator who can also edit alarm limits on the display (7168). */
    public static final int PANEL_OPERATOR_LIMITS = ALARM_LIMITS | ALARM_BLOCK | MAINT;

    private SimutPermissions() {
    }

    /** Returns true if every bit in {@code requested} is present in {@code caller}. */
    public static boolean isSubset(int requested, int caller) {
        return (requested & ~caller) == 0;
    }

    /** Human-readable list of permission names enabled in {@code mask}. */
    public static List<String> describe(int mask) {
        if (mask == FULL_ADMIN) {
            return List.of("FULL_ADMIN");
        }
        List<String> names = new ArrayList<>();
        if ((mask & DASHBOARD) != 0) names.add("DASHBOARD");
        if ((mask & HISTORY) != 0) names.add("HISTORY");
        if ((mask & LOGS) != 0) names.add("LOGS");
        if ((mask & SYS_CONFIG) != 0) names.add("SYS_CONFIG");
        if ((mask & NET_CONFIG) != 0) names.add("NET_CONFIG");
        if ((mask & FILE_READ) != 0) names.add("FILE_READ");
        if ((mask & FILE_UPLOAD) != 0) names.add("FILE_UPLOAD");
        if ((mask & FILE_DELETE) != 0) names.add("FILE_DELETE");
        if ((mask & USER_MGR) != 0) names.add("USER_MGR");
        if ((mask & CALIB) != 0) names.add("CALIB");
        if ((mask & ALARM_LIMITS) != 0) names.add("ALARM_LIMITS");
        if ((mask & ALARM_BLOCK) != 0) names.add("ALARM_BLOCK");
        if ((mask & MAINT) != 0) names.add("MAINT");
        return List.copyOf(names);
    }
}
