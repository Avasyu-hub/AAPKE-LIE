package in.aapkeliye.app.mesh;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Turns the relay back on after the phone restarts, if the user had it on. */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) return;
        boolean enabled = context.getSharedPreferences("aapke_liye_mesh", Context.MODE_PRIVATE)
                .getBoolean("relay_enabled", false);
        if (enabled && MeshRelayService.missingPermissions(context).isEmpty()) {
            try {
                MeshRelayService.start(context);
            } catch (Exception ignored) {
                // Android may refuse in some states; it starts again when the app is opened.
            }
        }
    }
}
