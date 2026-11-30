package in.aapkeliye.app.mesh;

import android.Manifest;
import android.app.Notification;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.IBinder;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;

import java.util.ArrayList;
import java.util.List;

import in.aapkeliye.mesh.core.MeshNode;
import in.aapkeliye.mesh.core.MeshPolicy;

/**
 * Keeps the claim relay running in the background (with a visible notification, as Android
 * requires): looks for nearby phones in short bursts to save battery, swaps packages and
 * receipts, and uploads everything it carries as soon as the phone has internet.
 */
public class MeshRelayService extends Service {
    static final int NOTIF_ID = 7301;
    private static volatile boolean running;

    private MeshEngine engine;
    private NearbyLink link;
    private ConnectivityManager.NetworkCallback netCallback;
    private boolean scanning;

    // ------------------------------------------------------------------ control

    public static void start(Context c) {
        Intent i = new Intent(c, MeshRelayService.class);
        ContextCompat.startForegroundService(c, i);
    }

    public static void stop(Context c) {
        c.stopService(new Intent(c, MeshRelayService.class));
    }

    public static boolean isRunning() { return running; }

    /** Permissions the relay needs on this Android version. */
    public static String[] requiredPermissions() {
        List<String> p = new ArrayList<>();
        if (Build.VERSION.SDK_INT >= 31) {
            p.add(Manifest.permission.BLUETOOTH_SCAN);
            p.add(Manifest.permission.BLUETOOTH_ADVERTISE);
            p.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        if (Build.VERSION.SDK_INT >= 33) {
            p.add(Manifest.permission.NEARBY_WIFI_DEVICES);
            p.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (Build.VERSION.SDK_INT <= 32) p.add(Manifest.permission.ACCESS_FINE_LOCATION);
        return p.toArray(new String[0]);
    }

    public static List<String> missingPermissions(Context c) {
        List<String> missing = new ArrayList<>();
        for (String perm : requiredPermissions()) {
            if (Manifest.permission.POST_NOTIFICATIONS.equals(perm)) continue;  // nice to have, not required
            if (ContextCompat.checkSelfPermission(c, perm) != PackageManager.PERMISSION_GRANTED) missing.add(perm);
        }
        return missing;
    }

    // ------------------------------------------------------------------ lifecycle

    @Override
    public void onCreate() {
        super.onCreate();
        engine = MeshEngine.get(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        int type = Build.VERSION.SDK_INT >= 29 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE : 0;
        try {
            ServiceCompat.startForeground(this, NOTIF_ID, buildNotification(this, engine), type);
        } catch (Exception e) {
            // Missing permissions (or not allowed to start now): stop instead of crashing.
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!missingPermissions(this).isEmpty()) {
            engine.lastEvent = "Allow nearby devices for the relay to work";
            stopSelf();
            return START_NOT_STICKY;
        }
        if (link == null) {
            link = new NearbyLink(this, engine);
            engine.setTransport(link);
            registerNetwork();
            running = true;
            loop();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        if (link != null) link.stopAll();
        engine.setTransport(new in.aapkeliye.mesh.core.MeshPorts.Transport() {
            public void sendControl(String p, byte[] m) {}
            public void sendPackage(String p, String c, byte[] d) {}
        });
        if (netCallback != null) {
            try {
                ((ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE)).unregisterNetworkCallback(netCallback);
            } catch (Exception ignored) {
                // already gone
            }
        }
        link = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }

    // ------------------------------------------------------------------ work loop

    /** Scan for a burst, rest, repeat. Uploads are tried every cycle and whenever internet returns. */
    private void loop() {
        if (!running || link == null) return;
        MeshPolicy p = engine.node().policy();
        boolean relayOk = engine.battery.charging() || engine.battery.percent() >= p.batteryFloorPercent;
        if (!link.radiosReady()) {
            engine.lastEvent = "Turn on Bluetooth or Wi-Fi so nearby phones can carry claims";
            link.stopAll();
            scanning = false;
        } else {
            link.startAdvertising();
            if (!scanning) {
                link.startDiscovery();
                scanning = true;
            } else {
                // Keep looking while phones are connected or we are charging; otherwise rest.
                if (link.peers() == 0 && !engine.battery.charging()) link.stopDiscovery();
                scanning = false;
            }
        }
        link.disconnectIdle();
        engine.tickAsync();
        refreshNotification(this);
        long next = (scanning ? p.scanSeconds : (relayOk ? p.sleepSeconds : p.sleepSeconds * 3)) * 1000L;
        link.post(this::loop, Math.max(10_000L, next));
    }

    private void registerNetwork() {
        ConnectivityManager cm = (ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
        netCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) engine.tickAsync();
            }
        };
        try {
            cm.registerDefaultNetworkCallback(netCallback);
        } catch (Exception ignored) {
            netCallback = null;
        }
    }

    // ------------------------------------------------------------------ notification

    static Notification buildNotification(Context c, MeshEngine engine) {
        String text;
        try {
            MeshNode.Status s = engine.status();
            if (!s.relayAllowed) text = "Paused to save battery · your own claims still go out";
            else if (s.carrying == 0) text = "On · ready to carry claims for people nearby";
            else text = "Carrying " + s.carrying + " claim" + (s.carrying == 1 ? "" : "s")
                    + (s.own > 0 ? " (" + s.own + " yours)" : "") + " · " + engine.peersConnected + " phone(s) nearby";
        } catch (Exception e) {
            text = "On";
        }
        return new NotificationCompat.Builder(c, MeshEngine.CHANNEL_RELAY)
                .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .setContentTitle("Aapke Liye claim relay")
                .setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text + (engine.lastEvent.isEmpty() ? "" : "\n" + engine.lastEvent)))
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setContentIntent(engine.openApp())
                .build();
    }

    static void refreshNotification(Context c) {
        if (!running) return;
        try {
            NotificationManagerCompat.from(c).notify(NOTIF_ID, buildNotification(c, MeshEngine.get(c)));
        } catch (SecurityException ignored) {
            // notifications not allowed
        }
    }
}
