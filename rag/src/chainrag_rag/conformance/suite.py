"""Suite de conformité : à exécuter sur le mock puis sur la passerelle Fabric.

Utilisation : hériter de GovernanceConformanceSuite et fournir une fixture `harness`.
"""
import uuid

import pytest

from chainrag_rag.contracts import (ContractError, DecisionSource, DecisionType, DocStatus,
                                    ErrorCode, Role, ScanVerdict, ValidationDecision,
                                    merkle_root, sha256_hex)

SVC = "svc_rag"
PIPELINE = "p1"
SCAN_HASH = sha256_hex(b"rapport-de-scan")


class Env:
    """Topologie standard + raccourcis, au-dessus d'un harnais."""

    def __init__(self, h):
        self.h, self.gov, self.storage = h, h.gov, h.storage
        h.create_workspace("WS-A", False)
        h.create_workspace("WS-B", False)
        h.create_workspace("WS-C", True)          # auto_approve_clean = True
        for m in ("manager_a1", "manager_a2"):
            h.grant_role(m, "WS-A", Role.WORKSPACE_MANAGER)
        h.grant_role("user_a", "WS-A", Role.END_USER)
        h.grant_role("auditor1", "WS-A", Role.AUDITOR)
        h.grant_role("admin1", "WS-A", Role.SYSTEM_ADMIN)
        h.grant_role("manager_b", "WS-B", Role.WORKSPACE_MANAGER)
        h.grant_role("user_b", "WS-B", Role.END_USER)
        h.grant_role("manager_c", "WS-C", Role.WORKSPACE_MANAGER)

    def upload(self, ws="WS-A", actor="manager_a1", data=None, doc_id=None, request_id=None):
        data = data if data is not None else uuid.uuid4().bytes
        cid = self.storage.put(data)
        manifest = merkle_root([sha256_hex(data)], PIPELINE)
        return self.gov.register_document(ws, "f.pdf", sha256_hex(data), cid, manifest,
                                          PIPELINE, actor, doc_id=doc_id, request_id=request_id)

    def scan(self, rec, verdict):
        return self.gov.record_scan_outcome(rec.doc_id, rec.version, verdict, SCAN_HASH, SVC)

    def decide(self, rec, by, kind=DecisionType.APPROVE, reason=None):
        d = ValidationDecision(doc_id=rec.doc_id, version=rec.version, decision=kind,
                               decided_by=by, decision_source=DecisionSource.HUMAN, reason=reason)
        return self.gov.record_decision(d, by)

    def indexed(self, rec, approver="manager_a2"):
        self.scan(rec, ScanVerdict.SUSPICIOUS)
        self.decide(rec, approver)
        return self.gov.mark_indexed(rec.doc_id, rec.version, SVC)


def code_of(fn, *a, **k):
    with pytest.raises(ContractError) as e:
        fn(*a, **k)
    return e.value.code


class GovernanceConformanceSuite:
    @pytest.fixture
    def harness(self):
        raise NotImplementedError("Fournir une fixture `harness` dans la sous-classe")

    @pytest.fixture
    def env(self, harness):
        return Env(harness)

    # ---- enregistrement et scan -------------------------------------------------
    def test_01_register_and_read(self, env):
        d = env.upload()
        assert d.status == DocStatus.UPLOADED and d.version == 1 and d.uploaded_by == "manager_a1"
        assert env.gov.get_document(d.doc_id, "user_a").doc_id == d.doc_id

    def test_02_clean_without_auto_approve_goes_to_review(self, env):
        d = env.upload()
        assert env.scan(d, ScanVerdict.CLEAN).status == DocStatus.PENDING_REVIEW

    def test_03_clean_auto_approved_then_indexed(self, env):
        d = env.upload(ws="WS-C", actor="manager_c")
        r = env.scan(d, ScanVerdict.CLEAN)
        assert r.status == DocStatus.APPROVED
        assert r.decision_source == DecisionSource.POLICY
        assert r.decided_by == "policy:auto_approve_clean"
        assert env.gov.mark_indexed(d.doc_id, 1, SVC).status == DocStatus.INDEXED

    def test_04_critical_rejected_automatically_and_final(self, env):
        d = env.upload()
        r = env.scan(d, ScanVerdict.CRITICAL)
        assert r.status == DocStatus.REJECTED and r.scan_verdict == ScanVerdict.CRITICAL
        assert r.scan_report_hash == SCAN_HASH
        assert code_of(env.gov.mark_indexed, d.doc_id, 1, SVC) == ErrorCode.FORBIDDEN_TRANSITION

    # ---- validation humaine et quatre yeux --------------------------------------
    def test_05_suspicious_blocked_then_validated_by_other_manager(self, env):
        d = env.upload()
        r = env.scan(d, ScanVerdict.SUSPICIOUS)
        assert r.status == DocStatus.PENDING_REVIEW
        assert code_of(env.gov.mark_indexed, d.doc_id, 1, SVC) == ErrorCode.FORBIDDEN_TRANSITION
        ok = env.decide(d, "manager_a2")
        assert ok.status == DocStatus.APPROVED and ok.decision_source == DecisionSource.HUMAN
        assert ok.decided_by == "manager_a2"

    def test_06_four_eyes_same_actor_refused(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        assert code_of(env.decide, d, "manager_a1") == ErrorCode.SAME_ACTOR
        assert env.gov.get_document(d.doc_id, "manager_a2").status == DocStatus.PENDING_REVIEW

    def test_07_human_reject_with_reason(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        r = env.decide(d, "manager_a2", DecisionType.REJECT, reason="contenu douteux")
        assert r.status == DocStatus.REJECTED

    def test_08_no_decision_on_final_status(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.CRITICAL)
        assert code_of(env.decide, d, "manager_a2") == ErrorCode.FORBIDDEN_TRANSITION

    # ---- rôles et Workspaces ----------------------------------------------------
    def test_09_end_user_cannot_upload_or_validate(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        assert code_of(env.upload, actor="user_a") == ErrorCode.ACCESS_DENIED
        assert code_of(env.decide, d, "user_a") == ErrorCode.ACCESS_DENIED

    def test_10_system_admin_has_no_power_on_content(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        assert code_of(env.decide, d, "admin1") == ErrorCode.ACCESS_DENIED
        assert code_of(env.gov.get_document, d.doc_id, "admin1") == ErrorCode.ACCESS_DENIED

    def test_11_scan_outcome_reserved_to_service(self, env):
        d = env.upload()
        assert code_of(env.gov.record_scan_outcome, d.doc_id, 1, ScanVerdict.CLEAN,
                       SCAN_HASH, "manager_a1") == ErrorCode.ACCESS_DENIED

    def test_12_other_workspace_denied(self, env):
        d = env.upload()
        assert code_of(env.gov.get_document, d.doc_id, "user_b") == ErrorCode.ACCESS_DENIED
        assert code_of(env.gov.get_documents, [d.doc_id], "user_b") == ErrorCode.ACCESS_DENIED
        assert code_of(env.upload, ws="WS-A", actor="manager_b") == ErrorCode.ACCESS_DENIED

    # ---- révocation et versions -------------------------------------------------
    def test_13_revoke_is_final_and_traced(self, env):
        d = env.indexed(env.upload())
        r = env.gov.revoke_document(d.doc_id, "erreur de contenu", "manager_a1")
        assert r.status == DocStatus.REVOKED and r.revoked_by == "manager_a1"
        assert r.decided_by == "manager_a2"
        assert code_of(env.gov.mark_indexed, d.doc_id, 1, SVC) == ErrorCode.FORBIDDEN_TRANSITION
        assert code_of(env.gov.revoke_document, d.doc_id, "encore", "manager_a1") \
            == ErrorCode.FORBIDDEN_TRANSITION

    def test_14_new_version_supersedes_old(self, env):
        d1 = env.indexed(env.upload())
        d2 = env.upload(doc_id=d1.doc_id)
        assert d2.version == 2 and d2.doc_id == d1.doc_id
        env.indexed(d2)
        assert env.gov.get_document(d1.doc_id, "user_a", version=1).status == DocStatus.SUPERSEDED
        assert env.gov.get_document(d1.doc_id, "user_a").version == 2

    # ---- lectures ---------------------------------------------------------------
    def test_15_pending_reviews_manager_only(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        ids = [r.doc_id for r in env.gov.get_pending_reviews("WS-A", "manager_a2")]
        assert d.doc_id in ids
        assert code_of(env.gov.get_pending_reviews, "WS-A", "user_a") == ErrorCode.ACCESS_DENIED

    def test_16_history_records_events_in_order(self, env):
        d = env.upload()
        env.scan(d, ScanVerdict.SUSPICIOUS)
        env.decide(d, "manager_a2")
        types = [e.event_type for e in env.gov.get_document_history(d.doc_id, "auditor1")]
        assert types == ["REGISTERED", "SCAN_OUTCOME", "DECISION"]

    def test_17_batch_read(self, env):
        a, b = env.upload(), env.upload()
        out = env.gov.get_documents([a.doc_id, b.doc_id, str(uuid.uuid4())], "user_a")
        assert {r.doc_id for r in out} == {a.doc_id, b.doc_id}

    def test_18_policy_and_accessible_workspaces(self, env):
        assert env.gov.get_workspace_policy("WS-C", SVC).auto_approve_clean is True
        assert env.gov.get_workspace_policy("WS-A", SVC).auto_approve_clean is False
        access = {(w.workspace_id, w.role) for w in env.gov.get_accessible_workspaces("user_a")}
        assert ("WS-A", Role.END_USER) in access and not any(w == "WS-B" for w, _ in access)

    # ---- idempotence, pannes, intégrité -----------------------------------------
    def test_19_idempotent_register(self, env):
        rid = str(uuid.uuid4())
        data = uuid.uuid4().bytes
        a = env.upload(data=data, request_id=rid)
        b = env.upload(data=data, request_id=rid)
        assert a.doc_id == b.doc_id and a.tx_id == b.tx_id

    def test_20_gateway_unavailable_is_fail_closed(self, env):
        d = env.upload()
        try:
            env.h.set_available(False)
        except NotImplementedError:
            pytest.skip("panne non simulable avec ce harnais")
        try:
            assert code_of(env.gov.get_document, d.doc_id, "user_a") == ErrorCode.GATEWAY_UNAVAILABLE
            assert code_of(env.gov.get_documents, [d.doc_id], "user_a") == ErrorCode.GATEWAY_UNAVAILABLE
        finally:
            env.h.set_available(True)

    def test_21_modified_file_detected_by_sha256(self, env):
        data = b"contenu original " + uuid.uuid4().bytes
        d = env.upload(data=data)
        assert sha256_hex(env.storage.get(d.cid)) == d.sha256          # état sain
        try:
            env.h.tamper_blob(d.cid, b"contenu modifie")
        except NotImplementedError:
            pytest.skip("altération non simulable avec ce harnais")
        assert sha256_hex(env.storage.get(d.cid)) != d.sha256          # modification détectée

    def test_22_modified_chunk_detected_by_manifest(self, env):
        chunks = [b"chunk 0", b"chunk 1", b"chunk 2"]
        hashes = [sha256_hex(c) for c in chunks]
        data = uuid.uuid4().bytes
        cid = env.storage.put(data)
        d = env.gov.register_document("WS-A", "f.pdf", sha256_hex(data), cid,
                                      merkle_root(hashes, PIPELINE), PIPELINE, "manager_a1")
        assert merkle_root(hashes, PIPELINE) == d.chunk_manifest_hash
        forged = [hashes[0], sha256_hex(b"chunk 1 modifie"), hashes[2]]
        assert merkle_root(forged, PIPELINE) != d.chunk_manifest_hash