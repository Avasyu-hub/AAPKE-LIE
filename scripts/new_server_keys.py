"""Makes NEW private server keys to paste into Render -> Environment.

Run:  python scripts/new_server_keys.py
(needs:  pip install cryptography)

The old values in backend/deploy.env are public on GitHub, so anyone could use them.
Values set in Render win over deploy.env, so pasting these new ones there is enough.
Never commit the output, never paste it in a chat.
"""
import base64
import secrets

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
mesh_private = base64.b64encode(rsa_key.private_bytes(
    serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
)).decode()

values = {
    # Mesh encryption key. Also the root of the server's other secrets (photo codes,
    # witness links, audit log chain, DigiLocker token encryption).
    "MESH_PRIVATE_KEY": mesh_private,
    "MESH_RECEIPT_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
    # Officer logins: name:key pairs, comma separated. Give each officer their own key.
    "STAFF_API_KEYS": f"officer1:{secrets.token_urlsafe(24)},officer2:{secrets.token_urlsafe(24)}",
    "DASHBOARD_API_KEY": secrets.token_urlsafe(24),
}

print("\nPaste each of these into Render -> Environment (Key = left, Value = right):\n")
for k, v in values.items():
    print(f"{k}\n{v}\n")
print("Officer keys to log in on the 'For officials' page:",
      ", ".join(p.split(":", 1)[1] for p in values["STAFF_API_KEYS"].split(",")))
