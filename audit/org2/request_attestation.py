"""Request and independently verify an integrity attestation without downloading a document."""
import argparse
import getpass
import json
import secrets
from urllib.parse import quote

import httpx

from audit.signed_integrity import load_verifier_key, verify_attestation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("auditor_id")
    parser.add_argument("workspace_id")
    parser.add_argument("doc_id")
    parser.add_argument("version", type=int)
    parser.add_argument("--public-key", required=True)
    parser.add_argument("--filename", help="Original file name for legacy records")
    parser.add_argument("--backend", default="http://127.0.0.1:8002")
    args = parser.parse_args()
    nonce = secrets.token_hex(32)
    scope = {
        "auditor_id": args.auditor_id, "workspace_id": args.workspace_id, "doc_id": args.doc_id,
        "version": args.version, "nonce": nonce,
    }
    try:
        key = load_verifier_key(args.public_key)
        with httpx.Client(base_url=args.backend, timeout=120) as api:
            password = getpass.getpass("ChainRAG password: ")
            api.post("/auth/login", json={"user_id": args.auditor_id, "password": password}).raise_for_status()
            try:
                endpoint = (
                    f"/workspaces/{quote(args.workspace_id, safe='')}/audit/documents/"
                    f"{quote(args.doc_id, safe='')}/versions/{args.version}"
                )
                envelope = api.post(endpoint, json={"nonce": nonce, "filename": args.filename}).raise_for_status().json()
                verify_attestation(envelope, scope, key)
            finally:
                api.post("/auth/logout").raise_for_status()
    except (httpx.HTTPError, ValueError, OSError) as exc:
        parser.exit(1, f"Audit failed: {exc}\n")
    print(json.dumps(envelope, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
