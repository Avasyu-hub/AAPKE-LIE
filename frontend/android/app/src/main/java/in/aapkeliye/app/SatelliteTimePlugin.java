package in.aapkeliye.app;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;

import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Time from the GPS satellites, for damage photos (JavaScript side: src/utils/satelliteTime.ts).
 *
 * GPS satellites carry atomic clocks and the phone's GPS chip receives their time with every fix.
 * For the GPS provider, {@link Location#getTime()} is that satellite (UTC) time, and it does not
 * change when someone sets a different date in the phone's Settings. To get the satellite time at
 * the moment of the click (not at the moment of the fix), the time since the fix is measured with
 * the phone's boot-time counter ({@link SystemClock#elapsedRealtimeNanos()}), which also ignores
 * changes to the date setting. Works with no internet at all.
 *
 * Also reports whether the fix came from a fake-GPS ("mock location") app and whether the phone's
 * "Automatic date & time" setting is off, so the officer can see both.
 *
 *   start()  -> begins listening to the GPS chip while the camera is open
 *   latest() -> { fix, satTimeMs, phoneTimeMs, fixAgeMs, lat, lon, accuracy, mock, autoTime }
 *   stop()   -> stops listening
 */
@CapacitorPlugin(name = "SatelliteTime")
public class SatelliteTimePlugin extends Plugin {
    private static final long FRESH_LAST_KNOWN_MS = 2 * 60 * 1000L;

    private LocationManager manager;
    private LocationListener listener;
    private volatile Location last;

    private boolean hasPermission() {
        return ContextCompat.checkSelfPermission(getContext(), Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    private static long ageMs(Location l) {
        return (SystemClock.elapsedRealtimeNanos() - l.getElapsedRealtimeNanos()) / 1_000_000L;
    }

    @PluginMethod
    public void start(PluginCall call) {
        JSObject r = new JSObject();
        if (!hasPermission()) {
            r.put("available", false);
            r.put("reason", "permission");
            call.resolve(r);
            return;
        }
        manager = (LocationManager) getContext().getSystemService(Context.LOCATION_SERVICE);
        if (manager == null || !manager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            r.put("available", false);
            r.put("reason", "gps_off");
            call.resolve(r);
            return;
        }
        stopListening();
        try {
            Location known = manager.getLastKnownLocation(LocationManager.GPS_PROVIDER);
            if (known != null && ageMs(known) <= FRESH_LAST_KNOWN_MS) last = known;
            listener = new LocationListener() {
                @Override
                public void onLocationChanged(@NonNull Location location) {
                    last = location;
                }
            };
            manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, listener, Looper.getMainLooper());
            r.put("available", true);
        } catch (SecurityException e) {
            r.put("available", false);
            r.put("reason", "permission");
        }
        call.resolve(r);
    }

    @PluginMethod
    public void latest(PluginCall call) {
        JSObject r = new JSObject();
        Location l = last;
        r.put("phoneTimeMs", System.currentTimeMillis());
        r.put("autoTime", autoTimeOn());
        if (l == null) {
            r.put("fix", false);
            call.resolve(r);
            return;
        }
        long age = ageMs(l);
        r.put("fix", true);
        r.put("satTimeMs", l.getTime() + age);   // satellite time now = time of the fix + time since the fix
        r.put("fixSatTimeMs", l.getTime());
        r.put("fixAgeMs", age);
        r.put("lat", l.getLatitude());
        r.put("lon", l.getLongitude());
        r.put("accuracy", l.hasAccuracy() ? (double) l.getAccuracy() : -1.0);
        r.put("mock", isMock(l));
        call.resolve(r);
    }

    @PluginMethod
    public void stop(PluginCall call) {
        stopListening();
        call.resolve();
    }

    @Override
    protected void handleOnDestroy() {
        stopListening();
    }

    private void stopListening() {
        if (manager != null && listener != null) {
            try {
                manager.removeUpdates(listener);
            } catch (SecurityException ignored) {
                // permission was withdrawn: nothing to remove
            }
        }
        listener = null;
    }

    @SuppressWarnings("deprecation")
    private static boolean isMock(Location l) {
        return Build.VERSION.SDK_INT >= 31 ? l.isMock() : l.isFromMockProvider();
    }

    private boolean autoTimeOn() {
        try {
            return Settings.Global.getInt(getContext().getContentResolver(), Settings.Global.AUTO_TIME, 1) == 1;
        } catch (Exception e) {
            return true;
        }
    }
}
