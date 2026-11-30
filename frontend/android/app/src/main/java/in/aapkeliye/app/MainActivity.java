package in.aapkeliye.app;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

import in.aapkeliye.app.mesh.MeshRelayPlugin;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(MeshRelayPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
