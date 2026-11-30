package in.aapkeliye.mesh.core;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Store-and-forward relay logic for one phone.
 *
 * When two phones meet they swap HELLOs, each asks (WANT) for the packages it is missing, and
 * both pass on every server receipt they know. Any phone with internet uploads what it carries;
 * the server's signed receipt then spreads back through the mesh and every copy is deleted.
 * Packages sealed on this phone ("own") are never evicted and are uploaded first.
 */
public final class MeshNode {
    private final String nodeId;
    private final MeshStore store;
    private volatile MeshPolicy policy;
    private final MeshPorts.Transport transport;
    private final MeshPorts.Uploader uploader;
    private final MeshPorts.Battery battery;
    private final MeshPorts.Clock clock;
    private final MeshPorts.Listener listener;
    private volatile String serverReceiptKey;

    private final Map<String, List<Long>> acceptedByDevice = new HashMap<String, List<Long>>();
    private final Map<String, Set<String>> peerHas = new HashMap<String, Set<String>>();
    private final Set<String> requested = new HashSet<String>();

    public MeshNode(String nodeId, MeshStore store, MeshPolicy policy, MeshPorts.Transport transport,
                    MeshPorts.Uploader uploader, MeshPorts.Battery battery, MeshPorts.Clock clock,
                    MeshPorts.Listener listener, String serverReceiptKeyP256) {
        this.nodeId = nodeId;
        this.store = store;
        this.policy = policy;
        this.transport = transport;
        this.uploader = uploader;
        this.battery = battery;
        this.clock = clock;
        this.listener = listener == null ? new MeshPorts.NoopListener() : listener;
        this.serverReceiptKey = serverReceiptKeyP256;
    }

    public void updateServerInfo(MeshPolicy p, String receiptKeyP256) {
        if (p != null) policy = p;
        if (receiptKeyP256 != null && !receiptKeyP256.isEmpty()) serverReceiptKey = receiptKeyP256;
    }

    public MeshPolicy policy() { return policy; }

    // ------------------------------------------------------------------ own claims

    /** A claim sealed on this phone. Kept until the server's receipt comes back. */
    public synchronized Envelope enqueueOwn(byte[] packageJson) {
        Envelope e = Envelope.parseAndVerify(packageJson, policy.maxPackageBytes);
        if (store.receipt(e.claimId) != null) return e;  // already delivered
        if (store.get(e.claimId) == null) {
            store.put(new MeshStore.Item(e, true, clock.nowMs()), packageJson);
            listener.onPackageStored(e, true, null);
        }
        return e;
    }

    // ------------------------------------------------------------------ meeting other phones

    public synchronized void onPeerConnected(String peerId) {
        peerHas.put(peerId, new HashSet<String>());
        List<Protocol.Summary> carrying = new ArrayList<Protocol.Summary>();
        for (MeshStore.Item it : sortedForSending()) {
            if (!relayAllowed() && !it.own) continue;  // low battery: only offer our own claims
            Envelope e = it.envelope;
            carrying.add(new Protocol.Summary(e.claimId, e.size, e.urgent(), e.expiresAtMs));
        }
        List<String> receiptIds = new ArrayList<String>();
        for (MeshStore.StoredReceipt r : store.receipts()) receiptIds.add(r.receipt.claimId);
        transport.sendControl(peerId, Protocol.hello(nodeId, carrying, receiptIds));
    }

    public synchronized void onPeerDisconnected(String peerId) {
        peerHas.remove(peerId);
    }

    public synchronized void onControl(String peerId, byte[] data) {
        Protocol.Message m;
        try {
            m = Protocol.read(data);
        } catch (IllegalArgumentException e) {
            return;  // not ours / garbled: ignore
        }
        if (m.type == Protocol.HELLO) handleHello(peerId, m);
        else if (m.type == Protocol.WANT) handleWant(peerId, m);
        else if (m.type == Protocol.RECEIPT) for (byte[] r : m.receipts) acceptReceipt(r, peerId);
    }

    private void handleHello(String peerId, Protocol.Message m) {
        Set<String> has = new HashSet<String>();
        for (Protocol.Summary s : m.carrying) has.add(s.claimId);
        peerHas.put(peerId, has);

        // 1. Receipts the other phone does not know yet (tiny, always worth sending).
        Set<String> theirReceipts = new HashSet<String>(m.receiptIds);
        List<byte[]> give = new ArrayList<byte[]>();
        for (MeshStore.StoredReceipt r : store.receipts()) {
            boolean useful = !theirReceipts.contains(r.receipt.claimId);
            if (useful) give.add(r.receipt.json);
        }
        if (!give.isEmpty()) transport.sendControl(peerId, Protocol.receipts(give));

        // 2. Packages it carries that we are missing.
        if (!relayAllowed()) return;
        long now = clock.nowMs();
        List<Protocol.Summary> wanted = new ArrayList<Protocol.Summary>();
        for (Protocol.Summary s : m.carrying) {
            if (store.get(s.claimId) != null || store.receipt(s.claimId) != null) continue;
            if (s.expiresAtMs < now || s.size > policy.maxPackageBytes) continue;
            if (requested.contains(s.claimId)) continue;
            wanted.add(s);
        }
        Collections.sort(wanted, new Comparator<Protocol.Summary>() {
            public int compare(Protocol.Summary a, Protocol.Summary b) {
                if (a.urgent != b.urgent) return a.urgent ? -1 : 1;
                return Long.compare(a.expiresAtMs, b.expiresAtMs);  // closest to expiring first
            }
        });
        List<String> ids = new ArrayList<String>();
        long budget = freeBytesIncludingEvictable();
        int slots = freeSlotsIncludingEvictable();
        for (Protocol.Summary s : wanted) {
            if (slots <= 0 || s.size > budget) continue;
            ids.add(s.claimId);
            requested.add(s.claimId);
            budget -= s.size;
            slots--;
        }
        if (!ids.isEmpty()) transport.sendControl(peerId, Protocol.want(ids));
    }

    private void handleWant(String peerId, Protocol.Message m) {
        boolean relay = relayAllowed();
        for (String id : m.wanted) {
            MeshStore.Item it = store.get(id);
            if (it == null || (!relay && !it.own)) continue;
            byte[] data = store.read(id);
            if (data == null) continue;
            transport.sendPackage(peerId, id, data);
            listener.onPackageSent(it.envelope, peerId);
        }
    }

    /** A whole package arrived from a nearby phone. */
    public synchronized boolean onPackage(String peerId, String claimId, byte[] data) {
        requested.remove(claimId);
        Envelope e;
        try {
            e = Envelope.parseAndVerify(data, policy.maxPackageBytes);
        } catch (IllegalArgumentException ex) {
            listener.onRejected(claimId, "invalid package from nearby phone: " + ex.getMessage());
            return false;
        }
        if (!e.claimId.equals(claimId)) return false;
        if (store.get(e.claimId) != null || store.receipt(e.claimId) != null) return false;
        long now = clock.nowMs();
        if (e.expiresAtMs < now) return false;
        if (!relayAllowed()) return false;
        if (!rateOk(e.deviceKeyId, now)) {
            listener.onRejected(e.claimId, "too many packages from one phone this hour");
            return false;
        }
        if (!makeRoom(e.size)) return false;
        store.put(new MeshStore.Item(e, false, now), data);
        acceptedByDevice.get(e.deviceKeyId).add(now);
        listener.onPackageStored(e, false, peerId);
        return true;
    }

    // ------------------------------------------------------------------ internet + housekeeping

    /** Call regularly (and when the network comes back): drop expired copies, upload if online. */
    public void tick() {
        List<MeshStore.Item> toUpload;
        synchronized (this) {
            housekeeping();
            if (!uploader.online()) return;
            toUpload = sortedForSending();
        }
        for (MeshStore.Item it : toUpload) {
            byte[] data;
            synchronized (this) {
                if (store.get(it.envelope.claimId) == null) continue;  // removed meanwhile
                data = store.read(it.envelope.claimId);
            }
            if (data == null) continue;
            MeshPorts.UploadResult res = uploader.upload(data);  // network call outside the lock
            synchronized (this) {
                if (res.outcome == MeshPorts.UploadOutcome.DELIVERED && res.receiptJson != null) {
                    if (acceptReceipt(res.receiptJson, null)) listener.onDelivered(it.envelope.claimId, it.own);
                } else if (res.outcome == MeshPorts.UploadOutcome.REJECTED) {
                    store.remove(it.envelope.claimId);
                    listener.onRejected(it.envelope.claimId, "server refused the package: " + res.detail);
                } else if (!uploader.online()) {
                    return;
                }
            }
        }
    }

    private boolean acceptReceipt(byte[] json, String fromPeer) {
        Receipt r;
        try {
            r = Receipt.parseAndVerify(json, serverReceiptKey);
        } catch (IllegalArgumentException e) {
            return false;  // forged or unverifiable: never delete anything because of it
        }
        if (store.receipt(r.claimId) == null) {
            if (store.receipts().size() >= policy.maxReceipts) dropOldestReceipt();
            store.putReceipt(new MeshStore.StoredReceipt(r, clock.nowMs()));
        }
        MeshStore.Item it = store.get(r.claimId);
        boolean own = it != null && it.own;
        if (it != null) store.remove(r.claimId);
        requested.remove(r.claimId);
        listener.onReceipt(r, own);
        return true;
    }

    private void housekeeping() {
        long now = clock.nowMs();
        for (MeshStore.Item it : store.items()) {
            if (it.envelope.expiresAtMs < now) {
                store.remove(it.envelope.claimId);
                listener.onRejected(it.envelope.claimId, "package expired before delivery");
            }
        }
        for (MeshStore.StoredReceipt r : store.receipts()) {
            if (now - r.storedAtMs > policy.receiptKeepMs) store.removeReceipt(r.receipt.claimId);
        }
        for (Iterator<Map.Entry<String, List<Long>>> i = acceptedByDevice.entrySet().iterator(); i.hasNext(); ) {
            List<Long> times = i.next().getValue();
            for (Iterator<Long> t = times.iterator(); t.hasNext(); ) if (now - t.next() > 3600_000L) t.remove();
            if (times.isEmpty()) i.remove();
        }
    }

    // ------------------------------------------------------------------ limits

    public boolean relayAllowed() {
        if (battery.charging()) return true;
        if (policy.haltOnBatterySaver && battery.powerSave()) return false;
        return battery.percent() >= policy.batteryFloorPercent;
    }

    private boolean rateOk(String deviceKeyId, long now) {
        List<Long> times = acceptedByDevice.get(deviceKeyId);
        if (times == null) {
            times = new ArrayList<Long>();
            acceptedByDevice.put(deviceKeyId, times);
        }
        int recent = 0;
        for (long t : times) if (now - t <= 3600_000L) recent++;
        return recent < policy.perDeviceRatePerHour;
    }

    private long usedBytes() {
        long b = 0;
        for (MeshStore.Item it : store.items()) b += it.envelope.size;
        return b;
    }

    private long freeBytesIncludingEvictable() {
        long b = policy.maxStorageBytes - usedBytes();
        for (MeshStore.Item it : store.items()) if (!it.own) b += it.envelope.size;
        return b;
    }

    private int freeSlotsIncludingEvictable() {
        int s = policy.maxEnvelopes - store.items().size();
        for (MeshStore.Item it : store.items()) if (!it.own) s++;
        return s;
    }

    /** Free space for a new copy: drop relayed (never own) copies, normal before urgent, oldest first. */
    private boolean makeRoom(int size) {
        while (store.items().size() >= policy.maxEnvelopes || usedBytes() + size > policy.maxStorageBytes) {
            MeshStore.Item victim = null;
            for (MeshStore.Item it : store.items()) {
                if (it.own) continue;
                if (victim == null
                        || (victim.envelope.urgent() && !it.envelope.urgent())
                        || (victim.envelope.urgent() == it.envelope.urgent() && it.receivedAtMs < victim.receivedAtMs)) {
                    victim = it;
                }
            }
            if (victim == null) return false;
            store.remove(victim.envelope.claimId);
        }
        return true;
    }

    private void dropOldestReceipt() {
        MeshStore.StoredReceipt oldest = null;
        for (MeshStore.StoredReceipt r : store.receipts()) if (oldest == null || r.storedAtMs < oldest.storedAtMs) oldest = r;
        if (oldest != null) store.removeReceipt(oldest.receipt.claimId);
    }

    /** Own first, then urgent, then closest to expiring. */
    private List<MeshStore.Item> sortedForSending() {
        List<MeshStore.Item> list = new ArrayList<MeshStore.Item>(store.items());
        Collections.sort(list, new Comparator<MeshStore.Item>() {
            public int compare(MeshStore.Item a, MeshStore.Item b) {
                if (a.own != b.own) return a.own ? -1 : 1;
                if (a.envelope.urgent() != b.envelope.urgent()) return a.envelope.urgent() ? -1 : 1;
                return Long.compare(a.envelope.expiresAtMs, b.envelope.expiresAtMs);
            }
        });
        return list;
    }

    // ------------------------------------------------------------------ status for the app screen

    public static final class Status {
        public int carrying, own, receipts;
        public long bytes;
        public boolean relayAllowed;
        public final List<String> ownWaiting = new ArrayList<String>();
        public final List<String> ownDelivered = new ArrayList<String>();
    }

    public synchronized Status status(Set<String> ownClaimIds) {
        Status s = new Status();
        for (MeshStore.Item it : store.items()) {
            s.carrying++;
            s.bytes += it.envelope.size;
            if (it.own) {
                s.own++;
                s.ownWaiting.add(it.envelope.claimId);
            }
        }
        for (MeshStore.StoredReceipt r : store.receipts()) {
            s.receipts++;
            if (ownClaimIds != null && ownClaimIds.contains(r.receipt.claimId)) s.ownDelivered.add(r.receipt.claimId);
        }
        s.relayAllowed = relayAllowed();
        return s;
    }

    public MeshStore store() { return store; }
}
