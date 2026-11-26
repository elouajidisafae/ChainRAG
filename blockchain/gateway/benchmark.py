import time
from ipfs_client import compute_sha256, ipfs_upload, ipfs_download
from fabric_client import (
    fabric_register_document,
    fabric_validate_document,
    fabric_revoke_document,
    fabric_get_document,
    fabric_check_user_permission,
)

data = b"Test de performance ChainRAG " * 50
doc_id = f"DOC_PERF_{int(time.time())}"

t0 = time.perf_counter()
sha256 = compute_sha256(data)
cid = ipfs_upload(data, "perf.txt")
t_up = (time.perf_counter() - t0) * 1000

t0 = time.perf_counter()
_ = ipfs_download(cid)
t_down = (time.perf_counter() - t0) * 1000

t0 = time.perf_counter()
fabric_register_document(doc_id, sha256, cid, "WS_FINANCE", "asmae")
t_reg = (time.perf_counter() - t0) * 1000

t0 = time.perf_counter()
fabric_validate_document(doc_id, "manager_bob", "APPROVE", "OK")
t_val = (time.perf_counter() - t0) * 1000

t0 = time.perf_counter()
fabric_get_document(doc_id)
fabric_check_user_permission("WS_FINANCE", "asmae", "Document Manager")
t_query = (time.perf_counter() - t0) * 1000

t0 = time.perf_counter()
fabric_revoke_document(doc_id, "manager_bob", "Test revocation")
t_rev = (time.perf_counter() - t0) * 1000

print(f"IPFS upload + SHA256 : {t_up:.2f} ms")
print(f"IPFS download        : {t_down:.2f} ms")
print(f"Fabric register      : {t_reg:.2f} ms")
print(f"Fabric validate      : {t_val:.2f} ms")
print(f"Fabric query (RAG)   : {t_query:.2f} ms")
print(f"Fabric revoke        : {t_rev:.2f} ms")
