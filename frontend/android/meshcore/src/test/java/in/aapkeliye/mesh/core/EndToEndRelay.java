package in.aapkeliye.mesh.core;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;

/**
 * Real package (sealed by the web app's code) -> 3 offline phones -> real relief server -> receipt back.
 * Usage: java ... EndToEndRelay <package.json> <serverUrl> <serverKeyInfo.json> <receiptOut.json>
 */
public final class EndToEndRelay {
    public static void main(String[] args) throws Exception {
        byte[] pkg = Files.readAllBytes(Paths.get(args[0]));
        final String server = args[1];
        String keyInfo = new String(Files.readAllBytes(Paths.get(args[2])), StandardCharsets.UTF_8);
        String receiptKey = MiniJson.str(MiniJson.parseObject(keyInfo), "receipt_public_key_p256");
        MeshPolicy policy = MeshPolicy.fromServerKeyInfo(keyInfo);

        final Map<String, MeshNode> nodes = new HashMap<String, MeshNode>();
        final ArrayDeque<Runnable> q = new ArrayDeque<Runnable>();
        final boolean[] online = new boolean[3];
        final String[] ownReceipt = new String[1];
        String[] names = {"victim", "neighbour", "boat"};
        for (int i = 0; i < 3; i++) {
            final String me = names[i];
            final int idx = i;
            MeshPorts.Transport t = new MeshPorts.Transport() {
                public void sendControl(String peer, byte[] m) { q.add(() -> nodes.get(peer).onControl(me, m)); }
                public void sendPackage(String peer, String id, byte[] d) { q.add(() -> nodes.get(peer).onPackage(me, id, d)); }
            };
            MeshPorts.Uploader up = new MeshPorts.Uploader() {
                public boolean online() { return online[idx]; }
                public MeshPorts.UploadResult upload(byte[] data) { return post(server, data); }
            };
            MeshPorts.Battery bat = new MeshPorts.Battery() {
                public int percent() { return 70; }
                public boolean charging() { return false; }
                public boolean powerSave() { return false; }
            };
            nodes.put(me, new MeshNode(me, new MemoryStore(), policy, t, up, bat, System::currentTimeMillis,
                    new MeshPorts.NoopListener() {
                        public void onReceipt(Receipt r, boolean own) {
                            if (own) ownReceipt[0] = new String(r.json, StandardCharsets.UTF_8);
                        }
                    }, receiptKey));
        }
        Envelope e = nodes.get("victim").enqueueOwn(pkg);
        System.out.println("victim sealed claim " + e.claimId + " (" + pkg.length / 1024 + " KB, " + e.priority + ")");
        meet(nodes, q, "victim", "neighbour");
        meet(nodes, q, "neighbour", "boat");
        System.out.println("boat carries it: " + (nodes.get("boat").store().get(e.claimId) != null));
        online[2] = true;
        nodes.get("boat").tick();
        online[2] = false;
        System.out.println("boat delivered + got receipt: " + (nodes.get("boat").store().receipt(e.claimId) != null));
        meet(nodes, q, "boat", "neighbour");
        meet(nodes, q, "neighbour", "victim");
        boolean ok = ownReceipt[0] != null && nodes.get("victim").store().get(e.claimId) == null
                && nodes.get("neighbour").store().get(e.claimId) == null;
        System.out.println("receipt travelled back to the victim, all copies deleted: " + ok);
        if (ownReceipt[0] != null) Files.write(Paths.get(args[3]), ownReceipt[0].getBytes(StandardCharsets.UTF_8));
        if (!ok) System.exit(1);
    }

    static void meet(Map<String, MeshNode> n, ArrayDeque<Runnable> q, String a, String b) {
        n.get(a).onPeerConnected(b);
        n.get(b).onPeerConnected(a);
        while (!q.isEmpty()) q.poll().run();
    }

    static MeshPorts.UploadResult post(String server, byte[] data) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(server + "/mesh/envelopes").openConnection();
            c.setDoOutput(true);
            c.setRequestMethod("POST");
            c.setRequestProperty("Content-Type", "application/json");
            OutputStream o = c.getOutputStream();
            o.write(data);
            o.close();
            int code = c.getResponseCode();
            InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int k;
            while ((k = in.read(buf)) > 0) b.write(buf, 0, k);
            String body = b.toString("UTF-8");
            if (code != 200) return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.REJECTED, null, code + " " + body);
            int i = body.indexOf("\"receipt\"");
            int start = body.indexOf('{', i), depth = 0, end = start;
            for (; end < body.length(); end++) {
                char ch = body.charAt(end);
                if (ch == '{') depth++;
                if (ch == '}' && --depth == 0) break;
            }
            return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.DELIVERED,
                    body.substring(start, end + 1).getBytes(StandardCharsets.UTF_8), null);
        } catch (Exception ex) {
            return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.RETRY_LATER, null, ex.toString());
        }
    }
}
