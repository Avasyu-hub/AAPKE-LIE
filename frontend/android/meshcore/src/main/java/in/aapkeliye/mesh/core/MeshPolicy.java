package in.aapkeliye.mesh.core;

import java.util.Map;

/** Relay limits. Defaults match backend/rules/mesh_policy.json; the server's /mesh/public-key overrides them. */
public final class MeshPolicy {
    public long maxPackageBytes = 8L * 1024 * 1024 * 14 / 10 + 65536; // base64 + JSON overhead on top of 8 MiB
    public long maxStorageBytes = 120L * 1024 * 1024;
    public int maxEnvelopes = 40;
    public long ttlMs = 7L * 24 * 3600 * 1000;
    public int batteryFloorPercent = 25;
    public boolean haltOnBatterySaver = true;
    public int scanSeconds = 45;
    public int sleepSeconds = 60;
    public int perDeviceRatePerHour = 10;
    /** Receipts are small; keep them a while so they keep spreading and stop stale copies. */
    public long receiptKeepMs = 14L * 24 * 3600 * 1000;
    public int maxReceipts = 2000;

    /** Apply the server's /mesh/public-key response (kept from the last time we were online). */
    public static MeshPolicy fromServerKeyInfo(String json) {
        MeshPolicy p = new MeshPolicy();
        if (json == null || json.isEmpty()) return p;
        Map<String, Object> m = MiniJson.parseObject(json);
        double pkg = MiniJson.num(m, "max_package_bytes", -1);
        if (pkg > 0) p.maxPackageBytes = (long) (pkg * 1.4) + 65536;
        Map<String, Object> r = MiniJson.obj(m, "relay");
        p.maxStorageBytes = (long) (MiniJson.num(r, "max_relay_storage_mb", 120) * 1024 * 1024);
        p.maxEnvelopes = (int) MiniJson.num(r, "max_envelopes_per_device", p.maxEnvelopes);
        p.ttlMs = (long) (MiniJson.num(r, "ttl_seconds", p.ttlMs / 1000.0) * 1000);
        p.batteryFloorPercent = (int) MiniJson.num(r, "battery_floor_percent", p.batteryFloorPercent);
        Object halt = r.get("halt_on_battery_saver");
        if (halt instanceof Boolean) p.haltOnBatterySaver = (Boolean) halt;
        p.scanSeconds = (int) MiniJson.num(r, "duty_cycle_scan_seconds", p.scanSeconds);
        p.sleepSeconds = (int) MiniJson.num(r, "duty_cycle_sleep_seconds", p.sleepSeconds);
        p.perDeviceRatePerHour = (int) MiniJson.num(r, "per_device_rate_limit_per_hour", p.perDeviceRatePerHour);
        return p;
    }
}
