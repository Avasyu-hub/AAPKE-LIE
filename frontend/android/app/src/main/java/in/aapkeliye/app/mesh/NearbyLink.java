package in.aapkeliye.app.mesh;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.content.Context;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import androidx.annotation.NonNull;

import com.google.android.gms.nearby.Nearby;
import com.google.android.gms.nearby.connection.AdvertisingOptions;
import com.google.android.gms.nearby.connection.ConnectionInfo;
import com.google.android.gms.nearby.connection.ConnectionLifecycleCallback;
import com.google.android.gms.nearby.connection.ConnectionResolution;
import com.google.android.gms.nearby.connection.ConnectionsClient;
import com.google.android.gms.nearby.connection.DiscoveredEndpointInfo;
import com.google.android.gms.nearby.connection.DiscoveryOptions;
import com.google.android.gms.nearby.connection.EndpointDiscoveryCallback;
import com.google.android.gms.nearby.connection.Payload;
import com.google.android.gms.nearby.connection.PayloadCallback;
import com.google.android.gms.nearby.connection.PayloadTransferUpdate;
import com.google.android.gms.nearby.connection.Strategy;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import in.aapkeliye.mesh.core.MeshPorts;

/**
 * Finds other phones running Aapke Liye (Bluetooth + Wi-Fi, no internet needed), connects,
 * and moves relay messages and sealed packages between them.
 *
 * Small messages go as BYTES payloads. Packages (and big messages) go as FILE payloads,
 * announced by a small header so the receiver knows which claim each file is.
 */
final class NearbyLink implements MeshPorts.Transport {
    private static final String TAG = "AapkeLiyeMesh";
    static final String SERVICE_ID = "in.aapkeliye.mesh.v2";
    private static final Strategy STRATEGY = Strategy.P2P_CLUSTER;
    private static final byte T_CONTROL = 'C', T_HEADER = 'H', K_PACKAGE = 'P', K_CONTROL = 'K';
    private static final long IDLE_DISCONNECT_MS = 25_000, RESYNC_AFTER_MS = 90_000;

    private final Context ctx;
    private final MeshEngine engine;
    private final ConnectionsClient client;
    private final Handler main = new Handler(Looper.getMainLooper());

    private final Map<String, String> connected = new ConcurrentHashMap<>();      // endpointId -> remote node id
    private final Map<String, Long> activity = new ConcurrentHashMap<>();         // endpointId -> last activity
    private final Map<String, Long> lastSync = new ConcurrentHashMap<>();         // remote node id -> time
    private final Map<String, Boolean> pending = new ConcurrentHashMap<>();       // endpointIds being connected
    private final Map<Long, Header> headers = new ConcurrentHashMap<>();          // incoming payloadId -> header
    private final Map<Long, Payload> files = new ConcurrentHashMap<>();           // incoming payloadId -> file
    private final Map<Long, Boolean> filesDone = new ConcurrentHashMap<>();
    private final Map<Long, File> outgoing = new ConcurrentHashMap<>();           // outgoing temp files
    private volatile boolean advertising, discovering;

    private static final class Header {
        final byte kind;
        final String claimId;
        final String endpointId;

        Header(byte kind, String claimId, String endpointId) {
            this.kind = kind;
            this.claimId = claimId;
            this.endpointId = endpointId;
        }
    }

    NearbyLink(Context ctx, MeshEngine engine) {
        this.ctx = ctx.getApplicationContext();
        this.engine = engine;
        this.client = Nearby.getConnectionsClient(this.ctx);
    }

    // ------------------------------------------------------------------ radios

    static boolean bluetoothOn(Context c) {
        try {
            BluetoothManager bm = (BluetoothManager) c.getSystemService(Context.BLUETOOTH_SERVICE);
            BluetoothAdapter a = bm == null ? null : bm.getAdapter();
            return a != null && a.isEnabled();
        } catch (SecurityException e) {
            return false;
        }
    }

    static boolean wifiOn(Context c) {
        WifiManager wm = (WifiManager) c.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        return wm != null && wm.isWifiEnabled();
    }

    /** Nearby no longer switches radios on by itself: we need at least Bluetooth (Wi-Fi makes transfers fast). */
    boolean radiosReady() { return bluetoothOn(ctx) || wifiOn(ctx); }

    // ------------------------------------------------------------------ advertise + discover

    void startAdvertising() {
        if (advertising || !radiosReady()) return;
        AdvertisingOptions o = new AdvertisingOptions.Builder().setStrategy(STRATEGY).build();
        client.startAdvertising(engine.nodeId, SERVICE_ID, lifecycle, o)
                .addOnSuccessListener(v -> advertising = true)
                .addOnFailureListener(e -> Log.w(TAG, "advertising failed: " + e.getMessage()));
    }

    void startDiscovery() {
        if (discovering || !radiosReady()) return;
        DiscoveryOptions o = new DiscoveryOptions.Builder().setStrategy(STRATEGY).build();
        client.startDiscovery(SERVICE_ID, discovery, o)
                .addOnSuccessListener(v -> discovering = true)
                .addOnFailureListener(e -> Log.w(TAG, "discovery failed: " + e.getMessage()));
    }

    void stopDiscovery() {
        if (!discovering) return;
        client.stopDiscovery();
        discovering = false;
    }

    void stopAll() {
        client.stopDiscovery();
        client.stopAdvertising();
        client.stopAllEndpoints();
        discovering = advertising = false;
        for (String ep : connected.keySet()) engine.worker.execute(() -> engine.node().onPeerDisconnected(ep));
        connected.clear();
        pending.clear();
        for (File f : outgoing.values()) //noinspection ResultOfMethodCallIgnored
            f.delete();
        outgoing.clear();
        engine.peersConnected = 0;
    }

    int peers() { return connected.size(); }

    /** Disconnect phones we have finished syncing with, so radios are free for others. */
    void disconnectIdle() {
        long now = System.currentTimeMillis();
        for (Map.Entry<String, Long> e : activity.entrySet()) {
            if (connected.containsKey(e.getKey()) && now - e.getValue() > IDLE_DISCONNECT_MS) {
                client.disconnectFromEndpoint(e.getKey());
                onGone(e.getKey());
            }
        }
    }

    private final EndpointDiscoveryCallback discovery = new EndpointDiscoveryCallback() {
        @Override
        public void onEndpointFound(@NonNull String endpointId, @NonNull DiscoveredEndpointInfo info) {
            if (!SERVICE_ID.equals(info.getServiceId())) return;
            String remote = info.getEndpointName();
            // Only one side asks to connect (the smaller node id), so both phones never ask at once.
            if (remote.compareTo(engine.nodeId) <= 0) return;
            Long last = lastSync.get(remote);
            if (last != null && System.currentTimeMillis() - last < RESYNC_AFTER_MS) return;
            if (connected.containsKey(endpointId) || pending.containsKey(endpointId)) return;
            pending.put(endpointId, true);
            client.requestConnection(engine.nodeId, endpointId, lifecycle)
                    .addOnFailureListener(e -> pending.remove(endpointId));
        }

        @Override
        public void onEndpointLost(@NonNull String endpointId) {
            pending.remove(endpointId);
        }
    };

    private final ConnectionLifecycleCallback lifecycle = new ConnectionLifecycleCallback() {
        @Override
        public void onConnectionInitiated(@NonNull String endpointId, @NonNull ConnectionInfo info) {
            // Packages are signed and receipts are verified, so any nearby Aapke Liye phone may connect.
            pending.put(endpointId, true);
            activity.put(endpointId, System.currentTimeMillis());
            connected.put(endpointId, info.getEndpointName());
            client.acceptConnection(endpointId, payloads);
        }

        @Override
        public void onConnectionResult(@NonNull String endpointId, @NonNull ConnectionResolution result) {
            pending.remove(endpointId);
            if (!result.getStatus().isSuccess()) {
                connected.remove(endpointId);
                return;
            }
            activity.put(endpointId, System.currentTimeMillis());
            engine.peersConnected = connected.size();
            engine.worker.execute(() -> engine.node().onPeerConnected(endpointId));
            engine.changed();
        }

        @Override
        public void onDisconnected(@NonNull String endpointId) {
            onGone(endpointId);
        }
    };

    private void onGone(String endpointId) {
        String remote = connected.remove(endpointId);
        activity.remove(endpointId);
        pending.remove(endpointId);
        if (remote != null) lastSync.put(remote, System.currentTimeMillis());
        engine.peersConnected = connected.size();
        engine.worker.execute(() -> engine.node().onPeerDisconnected(endpointId));
        engine.changed();
    }

    // ------------------------------------------------------------------ sending

    @Override
    public void sendControl(String peerId, byte[] message) {
        if (message.length + 1 <= ConnectionsClient.MAX_BYTES_DATA_SIZE) {
            byte[] b = new byte[message.length + 1];
            b[0] = T_CONTROL;
            System.arraycopy(message, 0, b, 1, message.length);
            client.sendPayload(peerId, Payload.fromBytes(b));
            activity.put(peerId, System.currentTimeMillis());
        } else {
            sendFile(peerId, K_CONTROL, "", message);
        }
    }

    @Override
    public void sendPackage(String peerId, String claimId, byte[] packageJson) {
        sendFile(peerId, K_PACKAGE, claimId, packageJson);
    }

    private void sendFile(String peerId, byte kind, String claimId, byte[] data) {
        try {
            File tmp = File.createTempFile("mesh-out-", ".bin", ctx.getCacheDir());
            FileOutputStream out = new FileOutputStream(tmp);
            out.write(data);
            out.close();
            Payload file = Payload.fromFile(tmp);
            outgoing.put(file.getId(), tmp);
            ByteArrayOutputStream hb = new ByteArrayOutputStream();
            DataOutputStream h = new DataOutputStream(hb);
            h.writeByte(T_HEADER);
            h.writeLong(file.getId());
            h.writeByte(kind);
            h.writeUTF(claimId);
            h.flush();
            client.sendPayload(peerId, Payload.fromBytes(hb.toByteArray()));
            client.sendPayload(peerId, file);
            activity.put(peerId, System.currentTimeMillis());
        } catch (Exception e) {
            Log.w(TAG, "could not send to " + peerId + ": " + e.getMessage());
        }
    }

    // ------------------------------------------------------------------ receiving

    private final PayloadCallback payloads = new PayloadCallback() {
        @Override
        public void onPayloadReceived(@NonNull String endpointId, @NonNull Payload payload) {
            activity.put(endpointId, System.currentTimeMillis());
            if (payload.getType() == Payload.Type.BYTES) {
                byte[] b = payload.asBytes();
                if (b == null || b.length == 0) return;
                if (b[0] == T_CONTROL) {
                    final byte[] msg = new byte[b.length - 1];
                    System.arraycopy(b, 1, msg, 0, msg.length);
                    engine.worker.execute(() -> engine.node().onControl(endpointId, msg));
                } else if (b[0] == T_HEADER) {
                    try {
                        DataInputStream in = new DataInputStream(new java.io.ByteArrayInputStream(b, 1, b.length - 1));
                        long pid = in.readLong();
                        byte kind = in.readByte();
                        String claimId = in.readUTF();
                        headers.put(pid, new Header(kind, claimId, endpointId));
                        maybeDispatch(pid);
                    } catch (Exception ignored) {
                        // malformed header: ignore
                    }
                }
            } else if (payload.getType() == Payload.Type.FILE) {
                files.put(payload.getId(), payload);
            }
        }

        @Override
        public void onPayloadTransferUpdate(@NonNull String endpointId, @NonNull PayloadTransferUpdate u) {
            activity.put(endpointId, System.currentTimeMillis());
            long pid = u.getPayloadId();
            int st = u.getStatus();
            if (st == PayloadTransferUpdate.Status.IN_PROGRESS) return;
            File out = outgoing.remove(pid);
            if (out != null) {  // one of ours finished (or failed): drop the temp copy
                //noinspection ResultOfMethodCallIgnored
                out.delete();
                return;
            }
            if (st == PayloadTransferUpdate.Status.SUCCESS) {
                if (files.containsKey(pid)) {
                    filesDone.put(pid, true);
                    maybeDispatch(pid);
                }
            } else {  // FAILURE or CANCELED
                Payload p = files.remove(pid);
                headers.remove(pid);
                filesDone.remove(pid);
                if (p != null) discard(p);
            }
        }
    };

    private void maybeDispatch(long pid) {
        Header h = headers.get(pid);
        Payload p = files.get(pid);
        if (h == null || p == null || !filesDone.containsKey(pid)) return;
        headers.remove(pid);
        files.remove(pid);
        filesDone.remove(pid);
        engine.worker.execute(() -> {  // file reading + checks off the main thread
            final byte[] data;
            try {
                data = readFile(p, engine.node().policy().maxPackageBytes);
            } catch (Exception e) {
                Log.w(TAG, "could not read received file: " + e.getMessage());
                discard(p);
                return;
            }
            discard(p);
            if (h.kind == K_PACKAGE) engine.node().onPackage(h.endpointId, h.claimId, data);
            else engine.node().onControl(h.endpointId, data);
        });
    }

    @SuppressWarnings("deprecation")
    private byte[] readFile(Payload p, long max) throws Exception {
        Payload.File f = p.asFile();
        if (f == null) throw new IllegalStateException("no file");
        if (f.getSize() > max) throw new IllegalStateException("file too large");
        InputStream in;
        Uri uri = f.asUri();
        if (uri != null) in = ctx.getContentResolver().openInputStream(uri);
        else in = new FileInputStream(f.asJavaFile());
        if (in == null) throw new IllegalStateException("cannot open file");
        ByteArrayOutputStream b = new ByteArrayOutputStream((int) Math.max(1024, f.getSize()));
        byte[] buf = new byte[64 * 1024];
        int n;
        long total = 0;
        while ((n = in.read(buf)) > 0) {
            total += n;
            if (total > max) {
                in.close();
                throw new IllegalStateException("file too large");
            }
            b.write(buf, 0, n);
        }
        in.close();
        return b.toByteArray();
    }

    @SuppressWarnings("deprecation")
    private void discard(Payload p) {
        try {
            Payload.File f = p.asFile();
            if (f == null) return;
            Uri uri = f.asUri();
            if (uri != null) ctx.getContentResolver().delete(uri, null, null);
            else if (f.asJavaFile() != null) //noinspection ResultOfMethodCallIgnored
                f.asJavaFile().delete();
        } catch (Exception ignored) {
            // best effort
        }
    }

    void post(Runnable r, long delayMs) { main.postDelayed(r, delayMs); }
}
