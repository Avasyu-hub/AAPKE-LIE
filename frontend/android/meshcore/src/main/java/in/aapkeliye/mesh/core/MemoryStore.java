package in.aapkeliye.mesh.core;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.Map;

/** In-memory store (tests and simulations). */
public class MemoryStore implements MeshStore {
    private final Map<String, Item> items = new LinkedHashMap<String, Item>();
    private final Map<String, byte[]> data = new LinkedHashMap<String, byte[]>();
    private final Map<String, StoredReceipt> receipts = new LinkedHashMap<String, StoredReceipt>();

    public synchronized Collection<Item> items() { return new ArrayList<Item>(items.values()); }
    public synchronized Item get(String id) { return items.get(id); }
    public synchronized byte[] read(String id) { return data.get(id); }

    public synchronized void put(Item item, byte[] json) {
        items.put(item.envelope.claimId, item);
        data.put(item.envelope.claimId, json);
    }

    public synchronized void remove(String id) {
        items.remove(id);
        data.remove(id);
    }

    public synchronized Collection<StoredReceipt> receipts() { return new ArrayList<StoredReceipt>(receipts.values()); }
    public synchronized StoredReceipt receipt(String id) { return receipts.get(id); }
    public synchronized void putReceipt(StoredReceipt r) { receipts.put(r.receipt.claimId, r); }
    public synchronized void removeReceipt(String id) { receipts.remove(id); }
}
