package in.aapkeliye.app.mesh;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

import in.aapkeliye.mesh.core.MeshPorts;

/** Delivers a carried package to the relief server when this phone has working internet. */
final class HttpUploader implements MeshPorts.Uploader {
    private final Context ctx;
    private final MeshEngine engine;

    HttpUploader(Context ctx, MeshEngine engine) {
        this.ctx = ctx;
        this.engine = engine;
    }

    public boolean online() {
        if (!engine.configured()) return false;
        ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) return false;
        Network n = cm.getActiveNetwork();
        if (n == null) return false;
        NetworkCapabilities c = cm.getNetworkCapabilities(n);
        return c != null && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
    }

    public MeshPorts.UploadResult upload(byte[] packageJson) {
        HttpURLConnection con = null;
        try {
            con = (HttpURLConnection) new URL(engine.serverUrl() + "/mesh/envelopes").openConnection();
            con.setConnectTimeout(20_000);
            con.setReadTimeout(120_000);  // free servers can take a minute to wake up
            con.setDoOutput(true);
            con.setRequestMethod("POST");
            con.setRequestProperty("Content-Type", "application/json");
            con.setFixedLengthStreamingMode(packageJson.length);
            OutputStream out = con.getOutputStream();
            out.write(packageJson);
            out.close();
            int code = con.getResponseCode();
            String body = read(code < 400 ? con.getInputStream() : con.getErrorStream());
            if (code == 200) {
                JSONObject receipt = new JSONObject(body).optJSONObject("receipt");
                if (receipt == null) return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.RETRY_LATER, null, "no receipt");
                return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.DELIVERED,
                        receipt.toString().getBytes(StandardCharsets.UTF_8), null);
            }
            if (code == 400 || code == 409 || code == 413 || code == 422) {
                return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.REJECTED, null, code + " " + shorten(body));
            }
            return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.RETRY_LATER, null, "HTTP " + code);
        } catch (Exception e) {
            return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.RETRY_LATER, null, e.getClass().getSimpleName());
        } finally {
            if (con != null) con.disconnect();
        }
    }

    private static String read(InputStream in) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
        in.close();
        return b.toString("UTF-8");
    }

    private static String shorten(String s) { return s.length() > 160 ? s.substring(0, 160) : s; }
}
