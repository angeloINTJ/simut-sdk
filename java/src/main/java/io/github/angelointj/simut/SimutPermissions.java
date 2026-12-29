package io.github.angelointj.simut;

import java.util.ArrayList;
import java.util.List;

/**
 * Bitmask constants and helpers for SIMUT user permissions.
 */
public final class SimutPermissions {
    /** Permission to read the dashboard and the device status. */
    public static final int DASHBOARD = 0x0001;
    /** Permission to read the history. */
    public static final int HISTORY = 0x0002;
    /** Permission to read the system logs. */
    public static final int LOGS = 0x0004;
    /** Permission to read and change the system configuration. */
    public static final int SYS_CONFIG = 0x0008;
    /** Permission to change the network, Wi-Fi and server configuration. */
    public static final int NET_CONFIG = 0x0010;
    /** Permission to read files. */
    public static final int FILE_READ = 0x0020;
    /** Permission to upload files, including OTA updates. */
    public static final int FILE_UPLOAD = 0x0040;
    /** Permission to delete files. */
    public static final int FILE_DELETE = 0x0080;
    /** Permission to manage users: create, edit, remove, and reset their passwords and PINs. */
    public static final int USER_MGR = 0x0100;
    /** Permission to calibrate sensors and to write {@code /api/calib}, such as live sensor renames. */
    public static final int CALIB = 0x0200;
    /** Permission to edit the alarm limits. */
    public static final int ALARM_LIMITS = 0x0400;
    /** Permission to block and unblock alarms. */
    public static final int ALARM_BLOCK = 0x0800;
    /** Permission to use the maintenance mode, which opens maintenance windows. */
    public static final int MAINT = 0x1000;

    /** Permission to view display captures and live frames (v3.3.0-pro and later). */
    public static final int DISPLAY_VIEW = 0x2000;
    /** Permission to read and control live terminals (v3.3.0-pro+) and memory and flash monitors (v3.3.1-pro+). */
    public static final int TERMINAL_VIEW = 0x4000;

    /** Maximum grant on firmware before v3.3.0-pro. */
    public static final int LEGACY_ALL_BITS = 0x1FFF;
    /** Maximum grant from v3.3.0-pro on. Use {@link #LEGACY_ALL_BITS} for older devices. */
    public static final int ALL_BITS = LEGACY_ALL_BITS | DISPLAY_VIEW | TERMINAL_VIEW;
    /** Mask of the full administrator: {@code 0xFFFF} (65535), which also sets the bits that have no constant. */
    public static final int FULL_ADMIN = 0xFFFF;

    /**
     * Factory service-account mask of the {@code server} account (7433, without {@link #CALIB}), able to manage
     * users, panel roles, sensors, and alarms. From firmware v3.1.0-pro on, every device creates its {@code server}
     * account with this mask; for live sensor renames via {@code /api/calib} (recommended by the manual), use
     * {@link #SERVICE_ACCOUNT_WITH_CALIB}.
     */
    public static final int RECOMMENDED_SERVICE_ACCOUNT =
        DASHBOARD | SYS_CONFIG | USER_MGR | ALARM_LIMITS | ALARM_BLOCK | MAINT;

    /**
     * Service-account mask including {@link #CALIB} (7945 / 0x1F09) for live sensor renames via {@code /api/calib}. On
     * firmware v3.1.0-pro only an admin can add {@link #CALIB} to the {@code server} account.
     */
    public static final int SERVICE_ACCOUNT_WITH_CALIB = RECOMMENDED_SERVICE_ACCOUNT | CALIB;

    /** Panel operator able to block alarms and open maintenance windows (6144). */
    public static final int PANEL_OPERATOR = ALARM_BLOCK | MAINT;

    /** Panel operator who can also edit alarm limits on the display (7168). */
    public static final int PANEL_OPERATOR_LIMITS = ALARM_LIMITS | ALARM_BLOCK | MAINT;

    private SimutPermissions() {
    }

    /**
     * Returns true if every bit in {@code requested} is present in {@code caller}.
     *
     * @param requested the permission mask to grant
     * @param caller the permission mask of the account that grants it, which can only grant bits it holds
     * @return {@code true} if {@code caller} holds every bit of {@code requested}
     */
    public static boolean isSubset(int requested, int caller) {
        return (requested & ~caller) == 0;
    }

    /**
     * Human-readable list of permission names enabled in {@code mask}.
     *
     * @param mask the permission mask to describe
     * @return the names of the known bits set in {@code mask}, in bit order;
     *     only {@code "FULL_ADMIN"} when {@code mask} is {@link #FULL_ADMIN}
     */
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
        if ((mask & DISPLAY_VIEW) != 0) names.add("DISPLAY_VIEW");
        if ((mask & TERMINAL_VIEW) != 0) names.add("TERMINAL_VIEW");
        return List.copyOf(names);
    }
}
