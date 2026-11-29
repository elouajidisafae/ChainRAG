"""Initialize credentials and role-based accounts in the test installation."""
import os
from pathlib import Path
from secrets import token_hex

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.history_store import HistoryStore
from blockchain.gateway.fabric_client import fabric_list_global_auditors, fabric_set_global_auditor


def write_once(path, data):
    if path.exists():
        return
    temp = path.with_suffix(".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def main():
    os.umask(0o077)
    shared = Path("/audit-shared")
    private = Path("/audit-private/private.pem")
    key = (serialization.load_pem_private_key(private.read_bytes(), password=None)
           if private.exists() else Ed25519PrivateKey.generate())
    write_once(private, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    write_once(shared / "public.pem", key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    write_once(shared / "service-token", token_hex(32).encode())
    write_once(Path("/audit-encryption/report-aes-key"), token_hex(32).encode())

    marker = shared / "accounts-ready"
    if marker.exists():
        return
    password = os.environ["CHAINRAG_TEST_PASSWORD"]
    if not 12 <= len(password) <= 256:
        raise ValueError("CHAINRAG_TEST_PASSWORD must contain 12 to 256 characters.")
    store = HistoryStore(os.environ["CHAINRAG_DATABASE_URL"])
    store.initialize()
    existing = {account["user_id"] for account in store.list_accounts()}
    if "system_admin" not in existing:
        store.set_password("system_admin", password, system_admin=True)
    for account in ("workspace_manager", "document_manager", "end_user", "auditor"):
        if account not in existing:
            store.create_account(account, password, is_workspace_manager=account == "workspace_manager")
    if not any(row["user_id"] == "auditor" for row in fabric_list_global_auditors()):
        fabric_set_global_auditor("system_admin", "auditor", "AUDIT_MANDATE", True)
    write_once(marker, b"initialized\n")


if __name__ == "__main__":
    main()
