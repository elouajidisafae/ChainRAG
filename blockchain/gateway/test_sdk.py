import time
from ipfs_client import compute_sha256, ipfs_upload, verify_ipfs_integrity
from fabric_client import (
    fabric_register_document,
    fabric_get_document,
    fabric_validate_document,
    fabric_get_document_history,
    fabric_check_user_permission,
)

doc_id = f"DOC_TEST_{int(time.time())}"
content = b"Document test ChainRAG - Direction Financiere"

sha256 = compute_sha256(content)
cid = ipfs_upload(content, "test.txt")
print(f"[IPFS] CID={cid} | SHA256={sha256}")
assert verify_ipfs_integrity(cid, sha256)

reg = fabric_register_document(doc_id, sha256, cid, "WS_FINANCE", "asmae")
print(f"[Fabric] Enregistrement {doc_id} -> status={reg['status']} (tx={reg['tx_id'][:16]}...)")

val = fabric_validate_document(doc_id, "manager_bob", "APPROVE", "Validation OK")
print(f"[Fabric] Validation {doc_id} -> status={val['document']['status']} (tx={val['tx_id'][:16]}...)")

perm = fabric_check_user_permission("WS_FINANCE", "asmae", "Document Manager")
print(f"[RBAC] CheckPermission(WS_FINANCE, asmae, Document Manager) = {perm}")

hist = fabric_get_document_history(doc_id)
print(f"[History] {len(hist)} transactions enregistrees pour {doc_id}")
