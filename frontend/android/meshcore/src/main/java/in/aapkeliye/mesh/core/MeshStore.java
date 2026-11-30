package in.aapkeliye.mesh.core;

import java.util.Collection;

/** Where a phone keeps the packages and receipts it carries. Android: files in app storage. Tests: memory. */
public interface MeshStore {
    final class Item {
        public final Envelope envelope;
        public final boolean own;        // sealed on this phone (never evicted)
        public final long receivedAtMs;

        public Item(Envelope envelope, boolean own, long receivedAtMs) {
            this.envelope = envelope;
            this.own = own;
            this.receivedAtMs = receivedAtMs;
        }
    }

    final class StoredReceipt {
        public final Receipt receipt;
        public final long storedAtMs;

        public StoredReceipt(Receipt receipt, long storedAtMs) {
            this.receipt = receipt;
            this.storedAtMs = storedAtMs;
        }
    }

    Collection<Item> items();
    Item get(String claimId);
    byte[] read(String claimId);
    void put(Item item, byte[] packageJson);
    void remove(String claimId);

    Collection<StoredReceipt> receipts();
    StoredReceipt receipt(String claimId);
    void putReceipt(StoredReceipt r);
    void removeReceipt(String claimId);
}
