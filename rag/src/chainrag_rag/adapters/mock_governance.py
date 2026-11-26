"""Gouvernance en mémoire : applique les règles que Fabric appliquera."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from chainrag_rag.contracts.enums import (ALLOWED_TRANSITIONS, READ_ROLES, DecisionSource,
                                          DecisionType, DocStatus, ErrorCode, Role, ScanVerdict)
from chainrag_rag.contracts.errors import ContractError
from chainrag_rag.contracts.models import (DocumentRecord, HistoryEvent, ValidationDecision,
                                           WorkspaceAccess, WorkspacePolicy)

MAX_BATCH = 50


class MockGovernance:
    def __init__(self, service_identities=("svc_rag",), clock: Optional[Callable[[], datetime]] = None):
        self._services = set(service_identities)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._roles: dict[str, dict[str, Role]] = {}
        self._policies: dict[str, WorkspacePolicy] = {}
        self._docs: dict[tuple[str, int], DocumentRecord] = {}
        self._history: dict[str, list[HistoryEvent]] = {}
        self._idem: dict[tuple[str, str], DocumentRecord] = {}
        self._tx = 0
        self.available = True          # False = simule Fabric injoignable

    # ------------------------------------------------------------------ préparation (tests / démo)
    def create_workspace(self, workspace_id: str, auto_approve_clean: bool = False) -> None:
        self._policies[workspace_id] = WorkspacePolicy(
            workspace_id=workspace_id, auto_approve_clean=auto_approve_clean)

    def grant_role(self, user: str, workspace_id: str, role: Role) -> None:
        self._roles.setdefault(user, {})[workspace_id] = role

    # ------------------------------------------------------------------ outils internes
    def _up(self):
        if not self.available:
            raise ContractError(ErrorCode.GATEWAY_UNAVAILABLE, "Gouvernance indisponible")

    def _next_tx(self) -> str:
        self._tx += 1
        return f"mocktx-{self._tx:06d}"

    def _role(self, actor: str, ws: str) -> Optional[Role]:
        return self._roles.get(actor, {}).get(ws)

    def _require_service(self, actor: str):
        if actor not in self._services:
            raise ContractError(ErrorCode.ACCESS_DENIED, "Réservé à l'identité de service")

    def _require_manager(self, actor: str, ws: str, doc_id: Optional[str] = None):
        if self._role(actor, ws) != Role.WORKSPACE_MANAGER:
            raise ContractError(ErrorCode.ACCESS_DENIED, "Rôle WORKSPACE_MANAGER requis", doc_id)

    def _require_read(self, actor: str, ws: str, doc_id: Optional[str] = None):
        if actor in self._services:
            return
        if self._role(actor, ws) not in READ_ROLES:
            raise ContractError(ErrorCode.ACCESS_DENIED, "Pas d'accès à ce Workspace", doc_id)

    def _versions(self, doc_id: str) -> list[DocumentRecord]:
        return sorted((r for (d, _), r in self._docs.items() if d == doc_id), key=lambda r: r.version)

    def _latest(self, doc_id: str) -> Optional[DocumentRecord]:
        v = self._versions(doc_id)
        return v[-1] if v else None

    def _get(self, doc_id: str, version: int) -> DocumentRecord:
        rec = self._docs.get((doc_id, version))
        if rec is None:
            raise ContractError(ErrorCode.NOT_FOUND, f"{doc_id} v{version} introuvable", doc_id)
        return rec

    def _once(self, op: str, request_id: Optional[str], fn):
        if request_id is None:
            return fn()
        key = (op, request_id)
        if key not in self._idem:
            self._idem[key] = fn()
        return self._idem[key]

    def _evolve(self, rec: DocumentRecord, new_status: DocStatus, event: str,
                decision: Optional[ValidationDecision] = None, **fields) -> DocumentRecord:
        if new_status not in ALLOWED_TRANSITIONS[rec.status]:
            raise ContractError(ErrorCode.FORBIDDEN_TRANSITION,
                                f"{rec.status.value} -> {new_status.value}", rec.doc_id)
        tx, now = self._next_tx(), self._clock()
        data = rec.model_dump()
        data.update(fields, status=new_status, tx_id=tx, timestamp=now)
        new = DocumentRecord.model_validate(data)
        if decision is not None:
            decision = decision.model_copy(update={"tx_id": tx, "decided_at": now})
        self._docs[(rec.doc_id, rec.version)] = new
        self._history[rec.doc_id].append(HistoryEvent(event_type=event, record=new, decision=decision))
        return new

    # ------------------------------------------------------------------ lecture
    def get_document(self, doc_id, actor, version=None):
        self._up()
        rec = self._get(doc_id, version) if version is not None else self._latest(doc_id)
        if rec is None:
            raise ContractError(ErrorCode.NOT_FOUND, f"{doc_id} introuvable", doc_id)
        self._require_read(actor, rec.workspace_id, doc_id)
        return rec

    def get_documents(self, doc_ids, actor):
        self._up()
        if len(doc_ids) > MAX_BATCH:
            raise ValueError(f"lot limité à {MAX_BATCH} documents")
        out = []
        for d in doc_ids:
            rec = self._latest(d)
            if rec is None:
                continue                      # inconnu : ignoré par le RAG
            self._require_read(actor, rec.workspace_id, d)
            out.append(rec)
        return out

    def get_accessible_workspaces(self, actor):
        self._up()
        return [WorkspaceAccess(workspace_id=w, role=r) for w, r in self._roles.get(actor, {}).items()]

    def get_workspace_policy(self, workspace_id, actor):
        self._up()
        if workspace_id not in self._policies:
            raise ContractError(ErrorCode.NOT_FOUND, f"Workspace {workspace_id} inconnu")
        if actor not in self._services and self._role(actor, workspace_id) is None:
            raise ContractError(ErrorCode.ACCESS_DENIED, "Pas d'accès à ce Workspace")
        return self._policies[workspace_id]

    def get_document_history(self, doc_id, actor):
        self._up()
        latest = self._latest(doc_id)
        if latest is None:
            raise ContractError(ErrorCode.NOT_FOUND, f"{doc_id} introuvable", doc_id)
        self._require_read(actor, latest.workspace_id, doc_id)
        return list(self._history[doc_id])

    def get_pending_reviews(self, workspace_id, actor):
        self._up()
        self._require_manager(actor, workspace_id)
        return [r for r in self._docs.values()
                if r.workspace_id == workspace_id and r.status == DocStatus.PENDING_REVIEW]

    # ------------------------------------------------------------------ écriture
    def register_document(self, workspace_id, filename, sha256, cid, chunk_manifest_hash,
                          pipeline_version, actor, doc_id=None, request_id=None):
        self._up()

        def run():
            self._require_manager(actor, workspace_id)
            if workspace_id not in self._policies:
                raise ContractError(ErrorCode.NOT_FOUND, f"Workspace {workspace_id} inconnu")
            if doc_id is None:
                new_id, version = str(uuid.uuid4()), 1
            else:
                latest = self._latest(doc_id)
                if latest is None:
                    raise ContractError(ErrorCode.NOT_FOUND, f"{doc_id} introuvable", doc_id)
                if latest.workspace_id != workspace_id:
                    raise ContractError(ErrorCode.ACCESS_DENIED, "Autre Workspace", doc_id)
                new_id, version = doc_id, latest.version + 1
            rec = DocumentRecord(
                doc_id=new_id, version=version, workspace_id=workspace_id, filename=filename,
                sha256=sha256, cid=cid, chunk_manifest_hash=chunk_manifest_hash,
                pipeline_version=pipeline_version, status=DocStatus.UPLOADED,
                uploaded_by=actor, tx_id=self._next_tx(), timestamp=self._clock())
            self._docs[(new_id, version)] = rec
            self._history.setdefault(new_id, []).append(HistoryEvent(event_type="REGISTERED", record=rec))
            return rec

        return self._once("register", request_id, run)

    def record_scan_outcome(self, doc_id, version, scan_verdict, scan_report_hash, actor, request_id=None):
        self._up()

        def run():
            self._require_service(actor)
            rec = self._get(doc_id, version)
            policy = self._policies[rec.workspace_id]
            decision = None
            if scan_verdict == ScanVerdict.CRITICAL:
                new, by = DocStatus.REJECTED, "policy:scan_critical"
                decision = ValidationDecision(
                    doc_id=doc_id, version=version, decision=DecisionType.REJECT, decided_by=by,
                    decision_source=DecisionSource.POLICY, reason="Verdict CRITICAL",
                    policy_version=policy.policy_version)
            elif scan_verdict == ScanVerdict.CLEAN and policy.auto_approve_clean:
                new, by = DocStatus.APPROVED, "policy:auto_approve_clean"
                decision = ValidationDecision(
                    doc_id=doc_id, version=version, decision=DecisionType.APPROVE, decided_by=by,
                    decision_source=DecisionSource.POLICY, policy_version=policy.policy_version)
            else:
                new, by = DocStatus.PENDING_REVIEW, None
            return self._evolve(rec, new, "SCAN_OUTCOME", decision=decision,
                                scan_verdict=scan_verdict, scan_report_hash=scan_report_hash,
                                decided_by=by,
                                decision_source=DecisionSource.POLICY if by else None)

        return self._once("scan", request_id, run)

    def record_decision(self, decision, actor, request_id=None):
        self._up()

        def run():
            if decision.decision == DecisionType.REVOKE:
                raise ContractError(ErrorCode.FORBIDDEN_TRANSITION,
                                    "Utiliser revoke_document pour révoquer", decision.doc_id)
            rec = self._get(decision.doc_id, decision.version)
            self._require_manager(actor, rec.workspace_id, rec.doc_id)
            if decision.decided_by != actor or decision.decision_source != DecisionSource.HUMAN:
                raise ContractError(ErrorCode.ACCESS_DENIED,
                                    "decided_by doit être l'acteur, source HUMAN", rec.doc_id)
            if rec.status != DocStatus.PENDING_REVIEW:
                raise ContractError(ErrorCode.FORBIDDEN_TRANSITION,
                                    f"{rec.status.value} n'attend pas de décision", rec.doc_id)
            if actor == rec.uploaded_by:
                raise ContractError(ErrorCode.SAME_ACTOR,
                                    "Un autre Manager doit valider ce document", rec.doc_id)
            new = DocStatus.APPROVED if decision.decision == DecisionType.APPROVE else DocStatus.REJECTED
            return self._evolve(rec, new, "DECISION", decision=decision,
                                decided_by=actor, decision_source=DecisionSource.HUMAN)

        return self._once("decision", request_id, run)

    def mark_indexed(self, doc_id, version, actor, request_id=None):
        self._up()

        def run():
            self._require_service(actor)
            rec = self._get(doc_id, version)
            new = self._evolve(rec, DocStatus.INDEXED, "INDEXED")
            for old in self._versions(doc_id):          # nouvelle version : les anciennes sont remplacées
                if old.version < version and old.status == DocStatus.INDEXED:
                    self._evolve(old, DocStatus.SUPERSEDED, "SUPERSEDED")
            return new

        return self._once("indexed", request_id, run)

    def revoke_document(self, doc_id, reason, actor, version=None, request_id=None):
        self._up()
        if not (reason or "").strip():
            raise ValueError("reason obligatoire")

        def run():
            latest = self._latest(doc_id)
            if latest is None:
                raise ContractError(ErrorCode.NOT_FOUND, f"{doc_id} introuvable", doc_id)
            self._require_manager(actor, latest.workspace_id, doc_id)
            if version is not None:
                targets = [self._get(doc_id, version)]
            else:
                targets = [r for r in self._versions(doc_id)
                           if r.status in (DocStatus.APPROVED, DocStatus.INDEXED)]
            if not targets:
                raise ContractError(ErrorCode.FORBIDDEN_TRANSITION, "Rien à révoquer", doc_id)
            last = None
            for r in targets:
                dec = ValidationDecision(doc_id=doc_id, version=r.version, decision=DecisionType.REVOKE,
                                         decided_by=actor, decision_source=DecisionSource.HUMAN, reason=reason)
                last = self._evolve(r, DocStatus.REVOKED, "REVOKED", decision=dec,
                                    revoked_by=actor)
            return last

        return self._once("revoke", request_id, run)