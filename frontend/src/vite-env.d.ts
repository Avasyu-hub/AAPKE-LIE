/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Member 2 backend, e.g. http://localhost:8000. Unset = demo mode with sample data. */
  readonly VITE_API_URL?: string;
  /** Member 3 (mesh relay). Default http://localhost:8002 */
  readonly VITE_MESH_URL?: string;
  /** Android builds: fingerprint of the native part, and the id of this screens bundle (self-update). */
  readonly VITE_NATIVE_FP?: string;
  readonly VITE_BUNDLE_ID?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
