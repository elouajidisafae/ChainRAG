import hashlib
import os
import requests

IPFS_API = os.environ.get("CHAINRAG_IPFS_RPC_URL", "http://127.0.0.1:5001/api/v0")


def compute_sha256(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


def ipfs_upload(file_bytes: bytes, filename: str = "document.bin") -> str:
    res = requests.post(
        f"{IPFS_API}/add",
        files={"file": (filename, file_bytes)},
        timeout=30,
    )
    res.raise_for_status()
    return res.json()["Hash"]


def ipfs_download(cid: str) -> bytes:
    res = requests.post(f"{IPFS_API}/cat", params={"arg": cid}, timeout=30)
    res.raise_for_status()
    return res.content


def verify_ipfs_integrity(cid: str, expected_sha256: str) -> bool:
    data = ipfs_download(cid)
    return compute_sha256(data) == expected_sha256
