package in.aapkeliye.app.mesh;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;

import java.io.File;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import in.aapkeliye.app.MainActivity;
import in.aapkeliye.mesh.core.Envelope;
import in.aapkeliye.mesh.core.FileStore;
import in.aapkeliye.mesh.core.MeshNode;
import in.aapkeliye.mesh.core.MeshPolicy;
import in.aapkeliye.mesh.core.MeshPorts;
import in.aapkeliye.mesh.core.Receipt;

/**
 * One relay engine per app process, shared by the background service and the app screen.
 * All relay work runs on a single background thread, in order.
 */
public final class MeshEngine {
    static final String CHANNEL_RELAY = "mesh_relay";
    static final String CHANNEL_RECEIPT = "mesh_receipt";
    private static final String PREFS = "aapke_liye_mesh";
    private static MeshEngine instance;

    public interface UiListener {
        void onReceipt(String claimId, boolean own, String receiptJson);
        void onChanged();
    }

    final Context app;
    final SharedPreferences prefs;
    final ExecutorService worker = Executors.newSingleThreadExecutor();   // relay logic, in order
    final ExecutorService net = Executors.newSingleThreadExecutor();      // uploads (can take minutes)
    final String nodeId;
    final AndroidBattery battery;
    final HttpUploader uploader;
    private MeshNode node;
    private FileStore store;
    private volatile UiListener ui;
    volatile String lastEvent = "";
    volatile int peersConnected = 0;

    public static synchronized MeshEngine get(Context ctx) {
        if (instance == null) instance = new MeshEngine(ctx.getApplicationContext());
        return instance;
    }

    private MeshEngine(Context app) {
        this.app = app;
        this.prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String id = prefs.getString("node_id", null);
        if (id == null) {
            id = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
            prefs.edit().putString("node_id", id).apply();
        }
        this.nodeId = id;
        this.battery = new AndroidBattery(app);
        this.uploader = new HttpUploader(app, this);
        createChannels();
    }

    public void setUiListener(UiListener l) { ui = l; }

    // ------------------------------------------------------------------ settings from the web app

    public void configure(String serverUrl, String keyInfoJson) {
        SharedPreferences.Editor e = prefs.edit();
        if (serverUrl != null && !serverUrl.isEmpty()) e.putString("server_url", serverUrl.replaceAll("/+$", ""));
        if (keyInfoJson != null && !keyInfoJson.isEmpty()) e.putString("key_info", keyInfoJson);
        e.apply();
        final MeshPolicy p = MeshPolicy.fromServerKeyInfo(keyInfoJson);
        final String rk = receiptKeyFrom(keyInfoJson);
        worker.execute(() -> {
            if (node != null) node.updateServerInfo(p, rk);
        });
    }

    String serverUrl() { return prefs.getString("server_url", ""); }

    boolean configured() { return !serverUrl().isEmpty() && !prefs.getString("key_info", "").isEmpty(); }

    static String receiptKeyFrom(String keyInfoJson) {
        try {
            return new org.json.JSONObject(keyInfoJson).optString("receipt_public_key_p256", "");
        } catch (Exception e) {
            return "";
        }
    }

    // ------------------------------------------------------------------ the relay node

    /** The relay node (created on first use). MeshNode itself is thread-safe. */
    synchronized MeshNode node(MeshPorts.Transport transport) {
        if (node == null) {
            String keyInfo = prefs.getString("key_info", "");
            MeshPolicy policy = MeshPolicy.fromServerKeyInfo(keyInfo);
            String rk = receiptKeyFrom(keyInfo);
            store = new FileStore(new File(app.getFilesDir(), "mesh"), rk, policy.maxPackageBytes);
            node = new MeshNode(nodeId, store, policy, transport, uploader, battery, System::currentTimeMillis,
                    new Events(), rk);
        }
        return node;
    }

    private MeshPorts.Transport transport = new MeshPorts.Transport() {
        public void sendControl(String peerId, byte[] message) {}
        public void sendPackage(String peerId, String claimId, byte[] packageJson) {}
    };

    void setTransport(MeshPorts.Transport t) { transport = t; }

    MeshPorts.Transport transport() { return transportProxy; }

    /** The node keeps this proxy; the real Nearby transport can be swapped in and out. */
    private final MeshPorts.Transport transportProxy = new MeshPorts.Transport() {
        public void sendControl(String peerId, byte[] message) { transport.sendControl(peerId, message); }
        public void sendPackage(String peerId, String claimId, byte[] json) { transport.sendPackage(peerId, claimId, json); }
    };

    MeshNode node() { return node(transportProxy); }

    /** A claim sealed on this phone. Returns the claim ID. Runs on the caller's thread (waits). */
    public String enqueueOwn(final byte[] packageJson) throws Exception {
        java.util.concurrent.Future<String> f = worker.submit(() -> {
            Envelope e = node().enqueueOwn(packageJson);
            Set<String> own = ownIds();
            own.add(e.claimId);
            prefs.edit().putStringSet("own_ids", own).apply();
            return e.claimId;
        });
        String id = f.get();
        tickAsync();  // upload right away if we have internet
        return id;
    }

    Set<String> ownIds() { return new HashSet<>(prefs.getStringSet("own_ids", new HashSet<>())); }

    /** Housekeeping + upload when online. Uploads run off the relay thread (MeshNode.tick is thread-safe). */
    public void tickAsync() {
        final MeshNode n = node();
        net.execute(n::tick);
    }

    /** Safe from any thread (never waits on the relay thread, so it cannot deadlock). */
    public MeshNode.Status status() {
        return node().status(ownIds());
    }

    public String receiptJson(String claimId) {
        in.aapkeliye.mesh.core.MeshStore.StoredReceipt r = node().store().receipt(claimId);
        return r == null ? null : new String(r.receipt.json, java.nio.charset.StandardCharsets.UTF_8);
    }

    // ------------------------------------------------------------------ events -> app + notifications

    private final class Events extends MeshPorts.NoopListener {
        @Override
        public void onPackageStored(Envelope e, boolean own, String fromPeer) {
            lastEvent = own ? "Your claim is ready to travel" : "Carrying a claim for someone nearby";
            changed();
        }

        @Override
        public void onPackageSent(Envelope e, String toPeer) {
            lastEvent = "Passed a claim to a nearby phone";
            changed();
        }

        @Override
        public void onDelivered(String claimId, boolean own) {
            lastEvent = own ? "Your claim reached the relief office" : "Delivered a claim for someone";
            changed();
        }

        @Override
        public void onReceipt(Receipt r, boolean own) {
            boolean mine = own || ownIds().contains(r.claimId);
            UiListener l = ui;
            if (l != null) l.onReceipt(r.claimId, mine, new String(r.json, java.nio.charset.StandardCharsets.UTF_8));
            if (mine) notifyReceipt(r.claimId);
            changed();
        }

        @Override
        public void onRejected(String claimId, String reason) {
            lastEvent = "Skipped a claim: " + reason;
            changed();
        }
    }

    void changed() {
        UiListener l = ui;
        if (l != null) l.onChanged();
        MeshRelayService.refreshNotification(app);
    }

    // ------------------------------------------------------------------ notifications

    private void createChannels() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = app.getSystemService(NotificationManager.class);
        NotificationChannel relay = new NotificationChannel(CHANNEL_RELAY, "Claim relay", NotificationManager.IMPORTANCE_LOW);
        relay.setDescription("Passes relief claims between nearby phones when there is no network");
        NotificationChannel rc = new NotificationChannel(CHANNEL_RECEIPT, "Claim delivered", NotificationManager.IMPORTANCE_HIGH);
        rc.setDescription("Tells you when your claim reached the relief office");
        nm.createNotificationChannel(relay);
        nm.createNotificationChannel(rc);
    }

    PendingIntent openApp() {
        Intent i = new Intent(app, MainActivity.class);
        i.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(app, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private void notifyReceipt(String claimId) {
        try {
            NotificationCompat.Builder b = new NotificationCompat.Builder(app, CHANNEL_RECEIPT)
                    .setSmallIcon(android.R.drawable.stat_sys_upload_done)
                    .setContentTitle("Your claim reached the relief office")
                    .setContentText("Claim " + claimId + " was delivered. Open the app to track it.")
                    .setContentIntent(openApp())
                    .setAutoCancel(true);
            NotificationManagerCompat.from(app).notify(claimId.hashCode(), b.build());
        } catch (SecurityException ignored) {
            // notifications not allowed: the app screen still shows it
        }
    }
}
