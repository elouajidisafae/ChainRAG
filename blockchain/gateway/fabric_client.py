import hashlib
import json
import os
import subprocess
from pathlib import Path

NETWORK_DIR = Path(os.environ.get("CHAINRAG_FABRIC_STATE") or Path(__file__).resolve().parents[2] / "fabric" / "fabric-samples" / "test-network")
BIN_DIR = NETWORK_DIR.parent / "bin"
CONFIG_DIR = Path(os.environ.get("FABRIC_CFG_PATH") or NETWORK_DIR.parent / "config")
CHANNEL = "chainrag-channel"


def _org1_env() -> dict:
    env = os.environ.copy()
    env["PATH"] = f"{BIN_DIR}:{env.get('PATH', '')}"
    env["FABRIC_CFG_PATH"] = str(CONFIG_DIR)
    env["CORE_PEER_TLS_ENABLED"] = "true"
    env["CORE_PEER_LOCALMSPID"] = "Org1MSP"
    env["CORE_PEER_TLS_ROOTCERT_FILE"] = str(
        NETWORK_DIR / "organizations/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/tls/ca.crt"
    )
    env["CORE_PEER_MSPCONFIGPATH"] = str(
        NETWORK_DIR / "organizations/peerOrganizations/org1.example.com/users/Admin@org1.example.com/msp"
    )
    env["CORE_PEER_ADDRESS"] = os.environ.get("CHAINRAG_FABRIC_ORG1", "localhost:7051")
    return env


def _invoke(cc_name: str, fn: str, args: list, *, signer_msp: Path | None = None) -> dict:
    orderer_ca = NETWORK_DIR / "organizations/ordererOrganizations/example.com/orderers/orderer.example.com/msp/tlscacerts/tlsca.example.com-cert.pem"
    org1_ca = NETWORK_DIR / "organizations/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/tls/ca.crt"
    org2_ca = NETWORK_DIR / "organizations/peerOrganizations/org2.example.com/peers/peer0.org2.example.com/tls/ca.crt"

    payload = json.dumps({"function": fn, "Args": [str(a) for a in args]})
    cmd = [
        "peer", "chaincode", "invoke",
        "-o", os.environ.get("CHAINRAG_FABRIC_ORDERER", "localhost:7050"),
        "--ordererTLSHostnameOverride", "orderer.example.com",
        "--tls", "--cafile", str(orderer_ca),
        "-C", CHANNEL,
        "-n", cc_name,
        "--peerAddresses", os.environ.get("CHAINRAG_FABRIC_ORG1", "localhost:7051"), "--tlsRootCertFiles", str(org1_ca),
        "--peerAddresses", os.environ.get("CHAINRAG_FABRIC_ORG2", "localhost:9051"), "--tlsRootCertFiles", str(org2_ca),
        "--waitForEvent",
        "-c", payload,
    ]

    env = _org1_env()
    if signer_msp is not None:
        env["CORE_PEER_MSPCONFIGPATH"] = str(signer_msp)
    res = subprocess.run(cmd, cwd=str(NETWORK_DIR), env=env, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"Fabric invoke error ({fn}): {res.stderr.strip()}")

    return {"status": "OK", "function": fn, "args": args}


def _query(cc_name: str, fn: str, args: list):
    payload = json.dumps({"function": fn, "Args": [str(a) for a in args]})
    cmd = ["peer", "chaincode", "query", "-C", CHANNEL, "-n", cc_name, "-c", payload]

    res = subprocess.run(cmd, cwd=str(NETWORK_DIR), env=_org1_env(), capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        raise RuntimeError(f"Fabric query error ({fn}): {res.stderr.strip()}")

    out = res.stdout.strip()
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


def fabric_register_document(doc_id: str, sha256_hash: str, ipfs_cid: str, workspace_id: str, author_id: str, version: str = "1.0") -> dict:
    res = _invoke("document_registry", "RegisterDocument", [doc_id, sha256_hash, ipfs_cid, workspace_id, version, author_id])
    hist = fabric_get_document_history(doc_id)
    tx_id = hist[0]["tx_id"] if hist else ""
    return {**res, "doc_id": doc_id, "status": "PENDING", "tx_id": tx_id}


def fabric_register_document_with_merkle(
    doc_id: str, sha256_hash: str, ipfs_cid: str, workspace_id: str, author_id: str,
    version: str, merkle_root: str, merkle_format: str, chunk_count: int,
) -> dict:
    res = _invoke("document_registry", "RegisterDocumentWithMerkle", [
        doc_id, sha256_hash, ipfs_cid, workspace_id, version, author_id,
        merkle_root, merkle_format, chunk_count,
    ])
    return {**res, "doc_id": doc_id, "status": "PENDING"}


def reviewer_msp(user_id: str) -> Path | None:
    root = os.environ.get("CHAINRAG_FABRIC_REVIEWER_MSPS")
    if not root:
        return None
    directory = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
    msp = Path(root).expanduser().resolve() / directory / "msp"
    if msp.exists() and not (msp / "signcerts").is_dir():
        raise ValueError("Incomplete reviewer Fabric identity.")
    return msp if msp.is_dir() else None


def fabric_validate_document(doc_id: str, validator_id: str, decision: str, comment: str) -> dict:
    res = _invoke("document_registry", "ValidateDocument", [doc_id, validator_id, decision, comment], signer_msp=reviewer_msp(validator_id))
    doc = fabric_get_document(doc_id)
    hist = fabric_get_document_history(doc_id)
    tx_id = hist[0]["tx_id"] if hist else ""
    return {**res, "document": doc, "tx_id": tx_id}


def fabric_revoke_document(doc_id: str, user_id: str, reason: str) -> dict:
    res = _invoke("document_registry", "RevokeDocument", [doc_id, user_id, reason])
    hist = fabric_get_document_history(doc_id)
    tx_id = hist[0]["tx_id"] if hist else ""
    return {**res, "doc_id": doc_id, "status": "REVOKED", "tx_id": tx_id}


def fabric_get_document(doc_id: str) -> dict:
    return _query("document_registry", "GetDocument", [doc_id])


def fabric_get_document_version_history(doc_id: str, version: str):
    return _query("document_registry", "GetDocumentVersionHistory", [doc_id, version])


def fabric_get_document_history(doc_id: str) -> list:
    return _query("document_registry", "GetDocumentHistory", [doc_id])


def fabric_create_workspace(workspace_id: str, name: str, owner_id: str, actor: str = "") -> dict:
    if actor:
        return _invoke("workspace_governance", "CreateWorkspaceWithHistory", [workspace_id, name, owner_id, actor])
    return _invoke("workspace_governance", "CreateWorkspace", [workspace_id, name, owner_id])


def fabric_add_member(workspace_id: str, user_id: str, role: str) -> dict:
    return _invoke("workspace_governance", "AddMember", [workspace_id, user_id, role])


def fabric_revoke_member(workspace_id: str, user_id: str) -> dict:
    return _invoke("workspace_governance", "RevokeMember", [workspace_id, user_id])


def fabric_check_user_permission(workspace_id: str, user_id: str, required_role: str) -> bool:
    return _query("workspace_governance", "CheckPermission", [workspace_id, user_id, required_role]) is True


def fabric_stage_document_version(
    doc_id: str, version: str, sha256_hash: str, ipfs_cid: str, author_id: str,
    merkle_root: str, merkle_format: str, chunk_count: int,
) -> dict:
    return _invoke("document_registry", "StageDocumentVersion", [
        doc_id, version, sha256_hash, ipfs_cid, author_id, merkle_root, merkle_format, chunk_count,
    ])


def fabric_activate_document_version(doc_id: str, version: str, validator_id: str, comment: str) -> dict:
    return _invoke("document_registry", "ActivateDocumentVersion", [doc_id, version, validator_id, comment], signer_msp=reviewer_msp(validator_id))


def fabric_get_document_version(doc_id: str, version: str) -> dict:
    return _query("document_registry", "GetDocumentVersion", [doc_id, version])


def fabric_list_user_workspaces(user_id: str) -> list[dict]:
    return _query("workspace_governance", "ListUserWorkspaces", [user_id])


def fabric_list_workspace_documents(workspace_id: str) -> list[dict]:
    return _query("document_registry", "ListWorkspaceDocuments", [workspace_id])


def fabric_list_document_versions(doc_id: str) -> list[dict]:
    return _query("document_registry", "ListDocumentVersions", [doc_id])


def fabric_reject_document_version(doc_id: str, version: str, validator_id: str, comment: str) -> dict:
    return _invoke("document_registry", "RejectDocumentVersion", [doc_id, version, validator_id, comment], signer_msp=reviewer_msp(validator_id))


def fabric_revoke_active_version(doc_id: str, version: str, user_id: str, reason: str) -> dict:
    return _invoke("document_registry", "RevokeActiveDocumentVersion", [doc_id, version, user_id, reason])


def fabric_list_workspaces() -> list[dict]:
    return _query("workspace_governance", "ListWorkspaces", [])


def fabric_list_workspace_members(workspace_id: str) -> dict:
    return _query("workspace_governance", "ListWorkspaceMembers", [workspace_id])


def fabric_set_managed_member(workspace_id: str, manager_id: str, user_id: str, role: str) -> dict:
    return _invoke("workspace_governance", "SetManagedMember", [workspace_id, manager_id, user_id, role])


def fabric_remove_managed_member(workspace_id: str, manager_id: str, user_id: str) -> dict:
    return _invoke("workspace_governance", "RemoveManagedMember", [workspace_id, manager_id, user_id])


def fabric_anchor_attestation(digest: str, workspace_id: str, doc_id: str, version: int, auditor_id: str) -> dict:
    _invoke("audit_registry", "AnchorAttestation", [digest, workspace_id, doc_id, version, auditor_id])
    return fabric_get_audit_anchor(digest)


def fabric_get_audit_anchor(digest: str):
    return _query("audit_registry", "GetAnchor", [digest])


def fabric_get_query_anchor(query_id: str):
    return _query("audit_registry", "GetQueryAnchor", [query_id])


def fabric_anchor_query_log(query_id: str, workspace_id: str, digest: str, auditor_id: str):
    try:
        _invoke("audit_registry", "AnchorQueryLog", [query_id, workspace_id, digest, auditor_id])
    except (RuntimeError, subprocess.TimeoutExpired):
        # The first transaction may already have committed, including during concurrent submissions.
        anchor = fabric_get_query_anchor(query_id)
        if not anchor:
            raise
        return anchor
    return fabric_get_query_anchor(query_id)



def fabric_anchor_application_query(query_id: str, workspace_id: str, digest: str):
    signer = NETWORK_DIR / "organizations/peerOrganizations/org1.example.com/users/User1@org1.example.com/msp"
    _invoke("audit_registry", "AnchorApplicationQueryLog", [query_id, workspace_id, digest], signer_msp=signer)
    return fabric_get_query_anchor(query_id)


def fabric_manage_workspace_access(workspace_id: str, user_id: str, role: str, active: bool):
    if role == "Workspace Manager":
        return _invoke("workspace_governance", "ReplaceWorkspaceManager", [workspace_id, user_id])
    return _invoke("workspace_governance", "SetWorkspaceAuditor", [workspace_id, user_id, str(active).lower()])


def fabric_change_workspace_role(workspace_id: str, actor: str, user_id: str, operation: str, role: str, reason: str):
    return _invoke("workspace_governance", "ChangeWorkspaceRole", [workspace_id, actor, user_id, operation, role, reason])


def fabric_list_role_history(workspace_id: str):
    return _query("workspace_governance", "ListRoleHistory", [workspace_id])


def fabric_anchor_case_event(event_id: str, workspace_id: str, case_id: str, digest: str):
    _invoke("audit_registry", "AnchorCaseEvent", [event_id, workspace_id, case_id, digest])
    return fabric_get_case_event_anchor(event_id)


def fabric_get_case_event_anchor(event_id: str):
    return _query("audit_registry", "GetCaseEventAnchor", [event_id])


def fabric_list_case_event_anchors(workspace_id: str, case_id: str):
    return _query("audit_registry", "ListCaseEventAnchors", [workspace_id, case_id])


def fabric_list_global_auditors():
    return _query("workspace_governance", "ListGlobalAuditors", [])


def fabric_set_global_auditor(actor_id: str, user_id: str, reason: str, active: bool):
    return _invoke("workspace_governance", "SetGlobalAuditor", [actor_id, user_id, reason, str(active).lower()])


def fabric_get_report(report_id: str):
    return _query("audit_registry", "GetReport", [report_id])


def fabric_list_reports(auditor_id: str):
    return _query("audit_registry", "ListReports", [auditor_id])


def fabric_anchor_report(report_id: str, report: dict):
    _invoke("audit_registry", "AnchorReport", [
        report_id, report["auditor_id"], json.dumps(report["workspace_ids"]),
        report["cid"], report["sha256"], report["key_id"],
    ])
    return fabric_get_report(report_id)
