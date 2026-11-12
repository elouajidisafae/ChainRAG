import pytest

from chainrag_rag.adapters.mock_governance import MockGovernance
from chainrag_rag.adapters.mock_storage import MockStorage
from chainrag_rag.contracts import (ContractError, DecisionSource, DecisionType, DocStatus,
                                    ErrorCode, GovernancePort, Role, ScanVerdict, StoragePort,
                                    ValidationDecision, merkle_root, sha256_hex)

SCAN_HASH = sha256_hex(b"rapport")


@pytest.fixture
def gov():
    g = MockGovernance()
    g.create_workspace("WS-A")
    g.create_workspace("WS-B")
    g.create_workspace("WS-C", auto_approve_clean=True)
    for u in ("manager_a1", "manager_a2"):
        g.grant_role(u, "WS-A", Role.WORKSPACE_MANAGER)
    g.grant_role("user_a", "WS-A", Role.END_USER)
    g.grant_role("admin1", "WS-A", Role.SYSTEM_ADMIN)
    g.grant_role("manager_b", "WS-B", Role.WORKSPACE_MANAGER)
    g.grant_role("user_b", "WS-B", Role.END_USER)
    g.grant_role("manager_c", "WS-C", Role.WORKSPACE_MANAGER)
    return g


def upload(g, ws="WS-A", actor="manager_a1", data=b"hello", doc_id=None):
    manifest = merkle_root([sha256_hex(data)], "p1")
    return g.register_document(ws, "f.pdf", sha256_hex(data), "bafymock" + sha256_hex(data)[:44],
                               manifest, "p1", actor, doc_id=doc_id)


def approve(doc, by, kind=DecisionType.APPROVE, reason=None):
    return ValidationDecision(doc_id=doc.doc_id, version=doc.version, decision=kind,
                              decided_by=by, decision_source=DecisionSource.HUMAN, reason=reason)


def code_of(fn, *a, **k):
    with pytest.raises(ContractError) as e:
        fn(*a, **k)
    return e.value.code


def to_indexed(g, doc, approver="manager_a2"):
    g.record_scan_outcome(doc.doc_id, doc.version, ScanVerdict.SUSPICIOUS, SCAN_HASH, "svc_rag")
    g.record_decision(approve(doc, approver), approver)
    return g.mark_indexed(doc.doc_id, doc.version, "svc_rag")


def test_mocks_respect_ports(gov):
    assert isinstance(gov, GovernancePort)
    assert isinstance(MockStorage(), StoragePort)


def test_register_and_read(gov):
    d = upload(gov)
    assert d.status == DocStatus.UPLOADED and d.version == 1
    assert gov.get_document(d.doc_id, "user_a").doc_id == d.doc_id


def test_clean_auto_approved_then_indexed(gov):
    d = upload(gov, ws="WS-C", actor="manager_c")
    r = gov.record_scan_outcome(d.doc_id, 1, ScanVerdict.CLEAN, SCAN_HASH, "svc_rag")
    assert r.status == DocStatus.APPROVED and r.decision_source == DecisionSource.POLICY
    assert gov.mark_indexed(d.doc_id, 1, "svc_rag").status == DocStatus.INDEXED


def test_critical_rejected_and_final(gov):
    d = upload(gov)
    r = gov.record_scan_outcome(d.doc_id, 1, ScanVerdict.CRITICAL, SCAN_HASH, "svc_rag")
    assert r.status == DocStatus.REJECTED
    assert code_of(gov.mark_indexed, d.doc_id, 1, "svc_rag") == ErrorCode.FORBIDDEN_TRANSITION


def test_four_eyes(gov):
    d = upload(gov)
    gov.record_scan_outcome(d.doc_id, 1, ScanVerdict.SUSPICIOUS, SCAN_HASH, "svc_rag")
    assert code_of(gov.record_decision, approve(d, "manager_a1"), "manager_a1") == ErrorCode.SAME_ACTOR
    ok = gov.record_decision(approve(d, "manager_a2"), "manager_a2")
    assert ok.status == DocStatus.APPROVED and ok.decision_source == DecisionSource.HUMAN


def test_end_user_cannot_validate_or_upload(gov):
    d = upload(gov)
    gov.record_scan_outcome(d.doc_id, 1, ScanVerdict.SUSPICIOUS, SCAN_HASH, "svc_rag")
    assert code_of(gov.record_decision, approve(d, "user_a"), "user_a") == ErrorCode.ACCESS_DENIED
    assert code_of(upload, gov, actor="user_a") == ErrorCode.ACCESS_DENIED
    assert code_of(gov.record_decision, approve(d, "admin1"), "admin1") == ErrorCode.ACCESS_DENIED


def test_other_workspace_denied(gov):
    d = upload(gov)
    assert code_of(gov.get_document, d.doc_id, "user_b") == ErrorCode.ACCESS_DENIED
    assert code_of(gov.get_document, d.doc_id, "admin1") == ErrorCode.ACCESS_DENIED


def test_revoke(gov):
    d = to_indexed(gov, upload(gov))
    r = gov.revoke_document(d.doc_id, "erreur de contenu", "manager_a1")
    assert r.status == DocStatus.REVOKED
    assert r.revoked_by == "manager_a1"
    assert r.decided_by == "manager_a2"
    assert code_of(gov.revoke_document, d.doc_id, "encore", "manager_a1") == ErrorCode.FORBIDDEN_TRANSITION


def test_new_version_supersedes_old(gov):
    d1 = to_indexed(gov, upload(gov))
    d2 = upload(gov, data=b"hello v2", doc_id=d1.doc_id)
    assert d2.version == 2 and d2.doc_id == d1.doc_id
    to_indexed(gov, d2)
    assert gov.get_document(d1.doc_id, "user_a", version=1).status == DocStatus.SUPERSEDED
    assert gov.get_document(d1.doc_id, "user_a").version == 2


def test_idempotent_register(gov):
    a = gov.register_document("WS-A", "f", sha256_hex(b"x"), "cid", sha256_hex(b"m"), "p1",
                              "manager_a1", request_id="req-1")
    b = gov.register_document("WS-A", "f", sha256_hex(b"x"), "cid", sha256_hex(b"m"), "p1",
                              "manager_a1", request_id="req-1")
    assert a.doc_id == b.doc_id and a.tx_id == b.tx_id


def test_gateway_unavailable_fail_closed(gov):
    d = upload(gov)
    gov.available = False
    assert code_of(gov.get_document, d.doc_id, "user_a") == ErrorCode.GATEWAY_UNAVAILABLE


def test_storage_and_tamper_detection():
    s = MockStorage()
    data = b"contenu original"
    cid = s.put(data)
    assert s.exists(cid) and s.get(cid) == data and s.put(data) == cid   # CID déterministe
    s.tamper(cid, b"contenu modifie")
    assert sha256_hex(s.get(cid)) != sha256_hex(data)                    # la modification est détectée
    s.available = False
    assert code_of(s.get, cid) == ErrorCode.GATEWAY_UNAVAILABLE


def test_merkle_root_deterministic_and_sensitive():
    h = [sha256_hex(b"a"), sha256_hex(b"b"), sha256_hex(b"c")]
    assert merkle_root(h, "p1") == merkle_root(h, "p1")
    assert merkle_root(h, "p1") != merkle_root(h, "p2")
    assert merkle_root(h, "p1") != merkle_root([h[0], h[2], h[1]], "p1")