#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import requests

NETWORK_DIR = Path(os.environ.get("CHAINRAG_FABRIC_STATE") or Path(__file__).resolve().parents[2] / "fabric" / "fabric-samples" / "test-network")
BIN_DIR = NETWORK_DIR.parent / "bin"
CONFIG_DIR = Path(os.environ.get("FABRIC_CFG_PATH") or NETWORK_DIR.parent / "config")
CHANNEL = "chainrag-channel"
IPFS_API = os.environ.get("CHAINRAG_IPFS_RPC_URL", "http://127.0.0.1:5001/api/v0")


def org2_env() -> dict:
    env = os.environ.copy()
    env["PATH"] = f"{BIN_DIR}:{env.get('PATH', '')}"
    env["FABRIC_CFG_PATH"] = str(CONFIG_DIR)
    env["CORE_PEER_TLS_ENABLED"] = "true"
    env["CORE_PEER_LOCALMSPID"] = "Org2MSP"
    env["CORE_PEER_TLS_ROOTCERT_FILE"] = str(
        NETWORK_DIR / "organizations/peerOrganizations/org2.example.com/peers/peer0.org2.example.com/tls/ca.crt"
    )
    env["CORE_PEER_MSPCONFIGPATH"] = str(
        NETWORK_DIR / "organizations/peerOrganizations/org2.example.com/users/Admin@org2.example.com/msp"
    )
    env["CORE_PEER_ADDRESS"] = os.environ.get("CHAINRAG_FABRIC_ORG2", "localhost:9051")
    return env


def query_org2(fn: str, args: list):
    payload = json.dumps({"function": fn, "Args": args})
    cmd = ["peer", "chaincode", "query", "-C", CHANNEL, "-n", "document_registry", "-c", payload]
    res = subprocess.run(cmd, cwd=str(NETWORK_DIR), env=org2_env(), capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip())
    return json.loads(res.stdout.strip())


def run_audit(doc_id: str, local_file: str = None):
    t0 = time.perf_counter()
    doc = query_org2("GetDocument", [doc_id])
    history = query_org2("GetDocumentHistory", [doc_id])

    ref_hash = doc["sha256_hash"]
    cid = doc["ipfs_cid"]
    status = doc["status"]

    print(f"--- Audit Org2 (peer0.org2.example.com:9051) ---")
    print(f"Document ID   : {doc['doc_id']} (Workspace: {doc['workspace_id']}, v{doc['version']})")
    print(f"Statut Ledger : {status}")
    print(f"CID IPFS      : {cid}")
    print(f"SHA256 Ledger : {ref_hash}")

    if local_file:
        print(f"Source        : fichier local ({local_file})")
        raw_bytes = Path(local_file).read_bytes()
    else:
        print(f"Source        : IPFS ({cid})")
        resp = requests.post(f"{IPFS_API}/cat", params={"arg": cid}, timeout=15)
        resp.raise_for_status()
        raw_bytes = resp.content

    calc_hash = hashlib.sha256(raw_bytes).hexdigest()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    print(f"SHA256 Calcule: {calc_hash}")

    if calc_hash == ref_hash and status == "APPROVED":
        print(f"\nResultat : [OK] Integrite et statut conformes ({elapsed_ms:.2f} ms)")
    elif calc_hash != ref_hash:
        print(f"\nResultat : [ERREUR] Falsification detectee - hash different ({elapsed_ms:.2f} ms)")
    else:
        print(f"\nResultat : [NON CONFORME] Fichier intact mais statut = {status} ({elapsed_ms:.2f} ms)")

    print("\nHistorique des transactions :")
    for idx, tx in enumerate(history, 1):
        rec = tx["record"]
        print(f"  {idx}. [{tx['timestamp']}] TxID={tx['tx_id']}")
        print(f"     status={rec['status']} | author={rec['author_id']} | validator={rec['validator_id'] or '-'}")
        if rec["validation_comment"]:
            print(f"     comment={rec['validation_comment']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verification d'audit externe (Org2)")
    parser.add_argument("doc_id", help="ID du document")
    parser.add_argument("--file", help="Fichier local a verifier", default=None)
    args = parser.parse_args()

    try:
        run_audit(args.doc_id, args.file)
    except Exception as err:
        print(f"Erreur: {err}", file=sys.stderr)
        sys.exit(1)
