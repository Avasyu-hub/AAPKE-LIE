package in.aapkeliye.mesh.core;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.PrivateKey;
import java.security.SecureRandom;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

/**
 * Plain-Java tests of the relay core with simulated phones (no Android needed).
 * Run: java in.aapkeliye.mesh.core.MeshSimulation   (exit code 0 = all passed)
 */
public final class MeshSimulation {
    static int passed, failed;

    static void check(boolean ok, String what) {
        if (ok) { passed++; System.out.println("  ok   " + what); }
        else { failed++; System.out.println("  FAIL " + what); }
    }

    // ------------------------------------------------------------------ test fixtures

    static final SecureRandom RNG = new SecureRandom();
    static long NOW = Instant.parse("2026-11-30T06:00:00Z").toEpochMilli();
    static final MeshPorts.Clock CLOCK = () -> NOW;

    static KeyPair p256() throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec("secp256r1"));
        return g.generateKeyPair();
    }

    static String b64(byte[] b) { return Base64.getEncoder().encodeToString(b); }

    static byte[] derToRaw(byte[] der) {
        int rLen = der[3];
        byte[] r = new byte[rLen];
        System.arraycopy(der, 4, r, 0, rLen);
        int sLen = der[5 + rLen];
        byte[] s = new byte[sLen];
        System.arraycopy(der, 6 + rLen, s, 0, sLen);
        byte[] out = new byte[64];
        copyInt(r, out, 0);
        copyInt(s, out, 32);
        return out;
    }

    static void copyInt(byte[] v, byte[] out, int off) {
        int start = v.length > 32 ? v.length - 32 : 0;
        int len = v.length - start;
        System.arraycopy(v, start, out, off + 32 - len, len);
    }

    static byte[] sign(PrivateKey k, String text) throws Exception {
        Signature s = Signature.getInstance("SHA256withECDSA");
        s.initSign(k);
        s.update(text.getBytes(StandardCharsets.UTF_8));
        return derToRaw(s.sign());
    }

    static String iso(long ms) { return Instant.ofEpochMilli(ms).toString().replaceAll("\\.\\d+Z$", "Z"); }

    /** A v2 package the same way the app seals one (contents are random bytes: relays never open them). */
    static byte[] makePackage(KeyPair device, String claimId, String priority, int ctBytes, long createdMs, long ttlMs)
            throws Exception {
        byte[] ct = new byte[ctBytes];
        RNG.nextBytes(ct);
        String dkey = b64(device.getPublic().getEncoded());
        String created = iso(createdMs), expires = iso(createdMs + ttlMs);
        String head = "2|" + claimId + "|" + created + "|" + priority + "|" + expires + "|" + dkey;
        String sig = b64(sign(device.getPrivate(), head + "|" + Crypto.sha256Hex(ct)));
        String json = "{\"v\":2,\"claim_id\":" + MiniJson.quote(claimId) + ",\"created_at\":\"" + created
                + "\",\"priority\":\"" + priority + "\",\"expires_at\":\"" + expires + "\",\"device_key\":\"" + dkey
                + "\",\"alg\":\"RSA-OAEP-256+A256GCM\",\"key\":\"" + b64(new byte[512]) + "\",\"iv\":\"" + b64(new byte[12])
                + "\",\"ct\":\"" + b64(ct) + "\",\"sig\":\"" + sig + "\"}";
        return json.getBytes(StandardCharsets.UTF_8);
    }

    /** Fake relief server: checks the package signature and signs a receipt with its P-256 key. */
    static final class FakeServer {
        final KeyPair key;
        final Set<String> received = new HashSet<String>();

        FakeServer() throws Exception { key = p256(); }

        String receiptKey() { return b64(key.getPublic().getEncoded()); }

        byte[] receipt(String claimId) throws Exception {
            String at = iso(NOW), msg = "Your claim reached the relief office";
            String sig = b64(sign(key.getPrivate(), claimId + "|" + at + "|" + msg));
            return ("{\"claim_id\":" + MiniJson.quote(claimId) + ",\"created_at\":\"" + at + "\",\"message\":\"" + msg
                    + "\",\"signature_p256\":\"" + sig + "\"}").getBytes(StandardCharsets.UTF_8);
        }

        MeshPorts.UploadResult accept(byte[] pkg) {
            try {
                Envelope e = Envelope.parseAndVerify(pkg, 20_000_000);
                received.add(e.claimId);
                return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.DELIVERED, receipt(e.claimId), null);
            } catch (Exception ex) {
                return new MeshPorts.UploadResult(MeshPorts.UploadOutcome.REJECTED, null, ex.getMessage());
            }
        }
    }

    /** A simulated phone. */
    static final class Phone implements MeshPorts.Uploader, MeshPorts.Battery {
        final String id;
        final MeshNode node;
        final Net net;
        boolean online;
        int battery = 80;
        boolean charging, powerSave;
        final List<String> events = new ArrayList<String>();
        final Set<String> ownDelivered = new HashSet<String>();

        Phone(String id, Net net, MeshStore store, MeshPolicy policy) {
            this.id = id;
            this.net = net;
            this.node = new MeshNode(id, store, policy, net.transportFor(id), this, this, CLOCK, new MeshPorts.NoopListener() {
                public void onReceipt(Receipt r, boolean own) { if (own) ownDelivered.add(r.claimId); events.add("receipt:" + r.claimId); }
                public void onRejected(String c, String why) { events.add("rejected:" + c + ":" + why); }
            }, net.server.receiptKey());
        }

        public boolean online() { return online; }
        public MeshPorts.UploadResult upload(byte[] pkg) { return net.server.accept(pkg); }
        public int percent() { return battery; }
        public boolean charging() { return charging; }
        public boolean powerSave() { return powerSave; }

        boolean carries(String claimId) { return node.store().get(claimId) != null; }
        boolean knowsReceipt(String claimId) { return node.store().receipt(claimId) != null; }
    }

    /** Delivers messages between phones that are "in range", in order, without recursion. */
    static final class Net {
        final FakeServer server;
        final Map<String, Phone> phones = new HashMap<String, Phone>();
        final ArrayDeque<Runnable> queue = new ArrayDeque<Runnable>();
        long bytesSent;

        Net(FakeServer s) { server = s; }

        MeshPorts.Transport transportFor(final String from) {
            return new MeshPorts.Transport() {
                public void sendControl(final String peer, final byte[] msg) {
                    bytesSent += msg.length;
                    queue.add(() -> phones.get(peer).node.onControl(from, msg));
                }

                public void sendPackage(final String peer, final String claimId, final byte[] data) {
                    bytesSent += data.length;
                    queue.add(() -> phones.get(peer).node.onPackage(from, claimId, data));
                }
            };
        }

        Phone add(String id, MeshPolicy p) {
            Phone ph = new Phone(id, this, new MemoryStore(), p);
            phones.put(id, ph);
            return ph;
        }

        /** Two phones come within range: both say hello, then everything they trigger is delivered. */
        void meet(String a, String b) {
            phones.get(a).node.onPeerConnected(b);
            phones.get(b).node.onPeerConnected(a);
            while (!queue.isEmpty()) queue.poll().run();
            phones.get(a).node.onPeerDisconnected(b);
            phones.get(b).node.onPeerDisconnected(a);
        }

        void tickAll() { for (Phone p : phones.values()) p.node.tick(); }
    }

    // ------------------------------------------------------------------ scenarios

    static void chainDelivery() throws Exception {
        System.out.println("1. Offline chain: victim -> 3 relays -> phone with internet -> receipt back");
        Net net = new Net(new FakeServer());
        MeshPolicy p = new MeshPolicy();
        Phone a = net.add("victim", p), b = net.add("neighbour", p), c = net.add("volunteer", p), d = net.add("relief-boat", p);
        KeyPair dev = p256();
        byte[] pkg = makePackage(dev, "c-1", "urgent", 900_000, NOW, 7L * 86400_000);
        a.node.enqueueOwn(pkg);
        net.meet("victim", "neighbour");
        net.meet("neighbour", "volunteer");
        net.meet("volunteer", "relief-boat");
        check(d.carries("c-1"), "package reached the 4th phone with no internet anywhere");
        check(!net.server.received.contains("c-1"), "nothing uploaded while all phones are offline");
        d.online = true;
        net.tickAll();
        check(net.server.received.contains("c-1"), "phone with internet delivered it to the server");
        check(!d.carries("c-1") && d.knowsReceipt("c-1"), "delivering phone deleted its copy and kept the receipt");
        d.online = false;
        net.meet("relief-boat", "volunteer");
        net.meet("volunteer", "neighbour");
        check(!c.carries("c-1") && !b.carries("c-1"), "receipt spread back: relays deleted their copies");
        check(a.carries("c-1"), "victim still holds it until the receipt reaches them");
        net.meet("neighbour", "victim");
        check(!a.carries("c-1") && a.ownDelivered.contains("c-1"), "victim got 'Your claim reached the relief office'");
    }

    static void tamperAndForgery() throws Exception {
        System.out.println("2. Tampered packages and forged receipts");
        FakeServer server = new FakeServer();
        Net net = new Net(server);
        MeshPolicy p = new MeshPolicy();
        Phone a = net.add("a", p), b = net.add("b", p);
        byte[] pkg = makePackage(p256(), "c-2", "normal", 5000, NOW, 86400_000);
        String s = new String(pkg, StandardCharsets.UTF_8);
        int i = s.indexOf("\"ct\":\"") + 10;
        byte[] bad = (s.substring(0, i) + (s.charAt(i) == 'A' ? 'B' : 'A') + s.substring(i + 1)).getBytes(StandardCharsets.UTF_8);
        boolean threw = false;
        try { a.node.enqueueOwn(bad); } catch (IllegalArgumentException e) { threw = true; }
        check(threw, "a damaged package is refused even on the sealing phone");
        check(!b.node.onPackage("a", "c-2", bad), "relay refuses a damaged copy from a nearby phone");
        a.node.enqueueOwn(pkg);
        net.meet("a", "b");
        check(b.carries("c-2"), "intact copy is accepted");
        // Forged receipt (signed by someone else's key) must not delete anything.
        FakeServer impostor = new FakeServer();
        b.node.onControl("evil", Protocol.receipts(java.util.Collections.singletonList(impostor.receipt("c-2"))));
        check(b.carries("c-2") && !b.knowsReceipt("c-2"), "forged receipt ignored: copy kept");
        byte[] wrongId = makePackage(p256(), "c-3", "normal", 100, NOW, 86400_000);
        check(!b.node.onPackage("a", "c-999", wrongId), "package whose ID does not match the announced ID is refused");
        // Garbage control messages never crash.
        Random r = new Random(1);
        boolean crashed = false;
        for (int k = 0; k < 500; k++) {
            byte[] junk = new byte[r.nextInt(64)];
            r.nextBytes(junk);
            if (k % 3 == 0 && junk.length > 3) { junk[0] = 'A'; junk[1] = 'L'; junk[2] = 1; }
            try { b.node.onControl("x", junk); } catch (Throwable t) { crashed = true; }
        }
        check(!crashed, "500 random/garbled messages handled without a crash");
    }

    static void limits() throws Exception {
        System.out.println("3. Storage, battery, rate and expiry limits");
        Net net = new Net(new FakeServer());
        MeshPolicy p = new MeshPolicy();
        p.maxEnvelopes = 4;
        p.perDeviceRatePerHour = 100;
        Phone a = net.add("a", p), b = net.add("b", p);
        KeyPair dev = p256();
        b.node.enqueueOwn(makePackage(p256(), "own-b", "normal", 1000, NOW, 86400_000));
        for (int k = 0; k < 3; k++) a.node.enqueueOwn(makePackage(dev, "n" + k, "normal", 1000, NOW + k, 86400_000));
        net.meet("a", "b");
        check(b.node.store().items().size() == 4, "relay filled up to its limit (4)");
        Phone c = net.add("c", p);
        c.node.enqueueOwn(makePackage(dev, "u1", "urgent", 1000, NOW, 86400_000));
        net.meet("c", "b");
        check(b.carries("u1"), "urgent claim accepted on a full phone");
        check(b.carries("own-b"), "phone's own claim is never evicted");
        int normals = 0;
        for (MeshStore.Item it : b.node.store().items()) if (!it.own && !it.envelope.urgent()) normals++;
        check(normals == 2, "one relayed normal copy was evicted to make room");

        Phone low = net.add("low", p);
        low.battery = 15;
        net.meet("c", "low");
        check(!low.carries("u1"), "low-battery phone does not take on others' claims");
        low.node.enqueueOwn(makePackage(p256(), "own-low", "normal", 500, NOW, 86400_000));
        Phone e = net.add("e", p);
        net.meet("low", "e");
        check(e.carries("own-low"), "low-battery phone still sends out its own claim");
        low.charging = true;
        net.meet("c", "low");
        check(low.carries("u1"), "when charging, it relays again");

        MeshPolicy rp = new MeshPolicy();
        rp.perDeviceRatePerHour = 10;
        Net net2 = new Net(new FakeServer());
        Phone spam = net2.add("spam", rp), victim = net2.add("v", rp);
        KeyPair spammer = p256();
        for (int k = 0; k < 15; k++) spam.node.enqueueOwn(makePackage(spammer, "s" + k, "normal", 200, NOW, 86400_000));
        net2.meet("spam", "v");
        check(victim.node.store().items().size() == 10, "one phone can push at most 10 claims per hour to a relay");

        Phone x = net2.add("x", rp);
        x.node.enqueueOwn(makePackage(p256(), "short", "normal", 200, NOW, 3600_000));
        NOW += 2 * 3600_000;
        x.node.tick();
        check(!x.carries("short") && x.events.toString().contains("expired"), "expired package is dropped and reported");
    }

    static void persistence() throws Exception {
        System.out.println("4. Packages survive a phone restart (file storage)");
        File dir = new File(System.getProperty("java.io.tmpdir"), "meshstore-" + System.nanoTime());
        FakeServer server = new FakeServer();
        FileStore fs = new FileStore(dir, server.receiptKey(), 20_000_000);
        byte[] pkg = makePackage(p256(), "persist-1", "urgent", 20_000, NOW, 86400_000);
        fs.put(new MeshStore.Item(Envelope.parseAndVerify(pkg, 20_000_000), true, NOW), pkg);
        fs.putReceipt(new MeshStore.StoredReceipt(Receipt.parseAndVerify(server.receipt("other"), server.receiptKey()), NOW));
        java.nio.file.Files.write(new File(new File(dir, "packages"), "junk.json").toPath(), "{broken".getBytes());
        FileStore again = new FileStore(dir, server.receiptKey(), 20_000_000);
        MeshStore.Item it = again.get("persist-1");
        check(it != null && it.own && it.envelope.urgent(), "own urgent package reloaded after restart");
        check(again.receipt("other") != null, "receipt reloaded after restart");
        check(!new File(new File(dir, "packages"), "junk.json").exists(), "damaged file removed on load");
        again.remove("persist-1");
        check(new FileStore(dir, server.receiptKey(), 20_000_000).get("persist-1") == null, "removal is permanent");
    }

    static void randomMesh() throws Exception {
        System.out.println("5. Random flood zone: 40 phones, 25 claims, phones meet at random, 3 sometimes online");
        FakeServer server = new FakeServer();
        Net net = new Net(server);
        MeshPolicy p = new MeshPolicy();
        Random r = new Random(42);
        List<Phone> phones = new ArrayList<Phone>();
        for (int k = 0; k < 40; k++) phones.add(net.add("p" + k, p));
        for (int k = 0; k < 40; k++) phones.get(k).battery = 20 + r.nextInt(80);
        Set<String> claims = new HashSet<String>();
        for (int k = 0; k < 25; k++) {
            Phone owner = phones.get(3 + r.nextInt(37));
            String id = "rc-" + k;
            owner.node.enqueueOwn(makePackage(p256(), id, k % 5 == 0 ? "urgent" : "normal", 50_000 + r.nextInt(400_000), NOW, 7L * 86400_000));
            claims.add(id);
        }
        int rounds = 0;
        for (; rounds < 400; rounds++) {
            NOW += 5 * 60_000;
            for (int k = 0; k < 3; k++) phones.get(k).online = r.nextInt(10) == 0;  // gateways online 10% of the time
            for (int m = 0; m < 6; m++) {
                int x = r.nextInt(40), y = r.nextInt(40);
                if (x != y) net.meet("p" + x, "p" + y);
            }
            net.tickAll();
            if (server.received.containsAll(claims)) break;
        }
        check(server.received.containsAll(claims), "all 25 claims reached the server (after " + rounds + " rounds of 5 min)");
        for (int extra = 0; extra < 400; extra++) {
            int x = r.nextInt(40), y = r.nextInt(40);
            if (x != y) net.meet("p" + x, "p" + y);
        }
        int leftover = 0, owners = 0;
        for (Phone ph : phones) {
            for (MeshStore.Item it : ph.node.store().items()) if (claims.contains(it.envelope.claimId)) leftover++;
            owners += ph.ownDelivered.size();
        }
        check(leftover == 0, "receipts spread: no phone still carries a delivered claim");
        check(owners == 25, "every victim's phone got its own receipt");
        System.out.println("       (" + net.bytesSent / 1024 / 1024 + " MB moved phone-to-phone in total)");
    }

    public static void main(String[] args) throws Exception {
        chainDelivery();
        tamperAndForgery();
        limits();
        persistence();
        randomMesh();
        System.out.println("\n" + passed + " passed, " + failed + " failed");
        if (failed > 0) System.exit(1);
    }
}
