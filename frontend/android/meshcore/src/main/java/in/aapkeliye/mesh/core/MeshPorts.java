package in.aapkeliye.mesh.core;

/** What the relay core needs from the phone. Android implements these with Nearby Connections, HTTP and BatteryManager. */
public final class MeshPorts {
    private MeshPorts() {}

    /** Sends to a connected nearby phone. Small control messages and whole packages. */
    public interface Transport {
        void sendControl(String peerId, byte[] message);
        void sendPackage(String peerId, String claimId, byte[] packageJson);
    }

    public enum UploadOutcome { DELIVERED, RETRY_LATER, REJECTED }

    public static final class UploadResult {
        public final UploadOutcome outcome;
        public final byte[] receiptJson;   // when DELIVERED
        public final String detail;

        public UploadResult(UploadOutcome outcome, byte[] receiptJson, String detail) {
            this.outcome = outcome;
            this.receiptJson = receiptJson;
            this.detail = detail;
        }
    }

    /** Delivers a package to the relief server (POST /mesh/envelopes) when this phone has internet. */
    public interface Uploader {
        boolean online();
        UploadResult upload(byte[] packageJson);
    }

    public interface Battery {
        int percent();
        boolean charging();
        boolean powerSave();
    }

    public interface Clock { long nowMs(); }

    /** Events for the app screen and notifications. All optional. */
    public interface Listener {
        void onPackageStored(Envelope e, boolean own, String fromPeer);
        void onPackageSent(Envelope e, String toPeer);
        void onDelivered(String claimId, boolean own);
        void onReceipt(Receipt r, boolean own);
        void onRejected(String claimId, String reason);
    }

    public static class NoopListener implements Listener {
        public void onPackageStored(Envelope e, boolean own, String fromPeer) {}
        public void onPackageSent(Envelope e, String toPeer) {}
        public void onDelivered(String claimId, boolean own) {}
        public void onReceipt(Receipt r, boolean own) {}
        public void onRejected(String claimId, String reason) {}
    }
}
