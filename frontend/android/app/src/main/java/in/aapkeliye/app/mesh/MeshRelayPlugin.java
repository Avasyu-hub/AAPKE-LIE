package in.aapkeliye.app.mesh;

import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import androidx.core.app.ActivityCompat;

import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.nio.charset.StandardCharsets;
import java.util.List;

import in.aapkeliye.mesh.core.MeshNode;

/**
 * JavaScript side: `Capacitor.Plugins.MeshRelay` (see src/utils/meshNative.ts).
 * configure -> requestPermissions -> start -> enqueue(package) ... events: "receipt", "change".
 */
@CapacitorPlugin(name = "MeshRelay")
public class MeshRelayPlugin extends Plugin {
    private static final int PERMISSION_REQUEST = 7302;
    private MeshEngine engine;

    @Override
    public void load() {
        engine = MeshEngine.get(getContext());
        engine.setUiListener(new MeshEngine.UiListener() {
            @Override
            public void onReceipt(String claimId, boolean own, String receiptJson) {
                JSObject d = new JSObject();
                d.put("claimId", claimId);
                d.put("own", own);
                d.put("receipt", receiptJson);
                notifyListeners("receipt", d, true);
            }

            @Override
            public void onChanged() {
                notifyListeners("change", new JSObject());
            }
        });
        if (engine.prefs.getBoolean("relay_enabled", false) && MeshRelayService.missingPermissions(getContext()).isEmpty()) {
            MeshRelayService.start(getContext());
        }
    }

    @PluginMethod
    public void configure(PluginCall call) {
        String url = call.getString("serverUrl", "");
        String keyInfo = call.getString("keyInfo", "");
        if (url == null || url.isEmpty() || keyInfo == null || keyInfo.isEmpty()) {
            call.reject("serverUrl and keyInfo are required");
            return;
        }
        engine.configure(url, keyInfo);
        call.resolve();
    }

    @PluginMethod
    public void requestPermissions(PluginCall call) {
        List<String> missing = MeshRelayService.missingPermissions(getContext());
        String[] all = MeshRelayService.requiredPermissions();
        if (getActivity() != null && all.length > 0) {
            ActivityCompat.requestPermissions(getActivity(), all, PERMISSION_REQUEST);
        }
        JSObject r = new JSObject();
        r.put("requested", true);
        r.put("missingBefore", new JSArray(missing));
        call.resolve(r);
    }

    @PluginMethod
    public void start(PluginCall call) {
        List<String> missing = MeshRelayService.missingPermissions(getContext());
        if (!missing.isEmpty()) {
            call.reject("Allow 'Nearby devices' (and location on older phones) to turn on the relay", "PERMISSIONS");
            return;
        }
        engine.prefs.edit().putBoolean("relay_enabled", true).apply();
        MeshRelayService.start(getContext());
        call.resolve(status());
    }

    @PluginMethod
    public void stop(PluginCall call) {
        engine.prefs.edit().putBoolean("relay_enabled", false).apply();
        MeshRelayService.stop(getContext());
        call.resolve();
    }

    /** A claim package sealed on this phone (JSON text from sealClaimPackage). */
    @PluginMethod
    public void enqueue(PluginCall call) {
        String envelope = call.getString("envelope");
        if (envelope == null || envelope.isEmpty()) {
            call.reject("envelope is required");
            return;
        }
        try {
            String claimId = engine.enqueueOwn(envelope.getBytes(StandardCharsets.UTF_8));
            if (engine.prefs.getBoolean("relay_enabled", false) && !MeshRelayService.isRunning()
                    && MeshRelayService.missingPermissions(getContext()).isEmpty()) {
                MeshRelayService.start(getContext());
            }
            JSObject r = status();
            r.put("claimId", claimId);
            call.resolve(r);
        } catch (Exception e) {
            Throwable cause = e.getCause() != null ? e.getCause() : e;
            call.reject("Could not queue the claim: " + cause.getMessage());
        }
    }

    @PluginMethod
    public void status(PluginCall call) { call.resolve(status()); }

    @PluginMethod
    public void receipt(PluginCall call) {
        String id = call.getString("claimId");
        JSObject r = new JSObject();
        r.put("receipt", id == null ? null : engine.receiptJson(id));
        call.resolve(r);
    }

    @PluginMethod
    public void openSettings(PluginCall call) {
        String which = call.getString("which", "app");
        Intent i;
        if ("bluetooth".equals(which)) i = new Intent(Settings.ACTION_BLUETOOTH_SETTINGS);
        else if ("wifi".equals(which)) i = new Intent(Build.VERSION.SDK_INT >= 29 ? Settings.Panel.ACTION_WIFI : Settings.ACTION_WIFI_SETTINGS);
        else {
            i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
            i.setData(Uri.fromParts("package", getContext().getPackageName(), null));
        }
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(i);
        call.resolve();
    }

    private JSObject status() {
        JSObject r = new JSObject();
        try {
            MeshNode.Status s = engine.status();
            r.put("carrying", s.carrying);
            r.put("own", s.own);
            r.put("receipts", s.receipts);
            r.put("bytes", s.bytes);
            r.put("relayAllowed", s.relayAllowed);
            r.put("ownWaiting", new JSArray(s.ownWaiting));
            r.put("ownDelivered", new JSArray(s.ownDelivered));
        } catch (Exception e) {
            r.put("error", e.getMessage());
        }
        r.put("running", MeshRelayService.isRunning());
        r.put("enabled", engine.prefs.getBoolean("relay_enabled", false));
        r.put("configured", engine.configured());
        r.put("peers", engine.peersConnected);
        r.put("bluetoothOn", NearbyLink.bluetoothOn(getContext()));
        r.put("wifiOn", NearbyLink.wifiOn(getContext()));
        r.put("missingPermissions", new JSArray(MeshRelayService.missingPermissions(getContext())));
        r.put("battery", engine.battery.percent());
        r.put("charging", engine.battery.charging());
        r.put("lastEvent", engine.lastEvent);
        r.put("nodeId", engine.nodeId);
        return r;
    }
}
