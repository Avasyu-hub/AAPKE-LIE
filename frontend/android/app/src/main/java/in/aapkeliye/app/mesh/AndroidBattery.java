package in.aapkeliye.app.mesh;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;
import android.os.PowerManager;

import in.aapkeliye.mesh.core.MeshPorts;

/** Battery level, charging and battery-saver state, so relaying never drains a phone that is low. */
final class AndroidBattery implements MeshPorts.Battery {
    private final Context ctx;

    AndroidBattery(Context ctx) { this.ctx = ctx; }

    private Intent sticky() {
        return ctx.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
    }

    public int percent() {
        BatteryManager bm = (BatteryManager) ctx.getSystemService(Context.BATTERY_SERVICE);
        int p = bm == null ? -1 : bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
        if (p > 0) return p;
        Intent i = sticky();
        if (i == null) return 100;
        int level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
        return level < 0 || scale <= 0 ? 100 : Math.round(100f * level / scale);
    }

    public boolean charging() {
        Intent i = sticky();
        if (i == null) return false;
        int s = i.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
        return s == BatteryManager.BATTERY_STATUS_CHARGING || s == BatteryManager.BATTERY_STATUS_FULL;
    }

    public boolean powerSave() {
        PowerManager pm = (PowerManager) ctx.getSystemService(Context.POWER_SERVICE);
        return pm != null && pm.isPowerSaveMode();
    }
}
