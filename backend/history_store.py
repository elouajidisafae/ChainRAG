"""Private conversations and expiring sessions in PostgreSQL."""
import hashlib
import hmac
import secrets
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from audit.signed_integrity import canonical_bytes

SCHEMA = """
CREATE TABLE IF NOT EXISTS document_uploads (
    workspace_id text NOT NULL,
    doc_id text NOT NULL,
    version text NOT NULL,
    filename text NOT NULL,
    scan_verdict text NOT NULL,
    PRIMARY KEY (workspace_id, doc_id, version)
);
CREATE TABLE IF NOT EXISTS chat_users (
    user_id text PRIMARY KEY,
    password_hash text NOT NULL
);
ALTER TABLE chat_users ADD COLUMN IF NOT EXISTS is_workspace_manager boolean NOT NULL DEFAULT false;
ALTER TABLE chat_users ADD COLUMN IF NOT EXISTS is_system_admin boolean NOT NULL DEFAULT false;
ALTER TABLE chat_users ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS chat_sessions (
    token_hash text PRIMARY KEY,
    user_id text NOT NULL REFERENCES chat_users(user_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_challenges (
    auditor_id text NOT NULL REFERENCES chat_users(user_id),
    nonce text NOT NULL,
    PRIMARY KEY (auditor_id, nonce)
);
CREATE TABLE IF NOT EXISTS account_activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id text NOT NULL REFERENCES chat_users(user_id),
    workspace_id text,
    action text NOT NULL,
    target text NOT NULL,
    result text NOT NULL,
    tx_id text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS account_activity_by_user ON account_activity (user_id, occurred_at DESC);
CREATE TABLE IF NOT EXISTS rag_query_audit (
    query_id uuid PRIMARY KEY,
    workspace_id text NOT NULL,
    evidence jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_anchor_jobs (
    kind text NOT NULL,
    ref text NOT NULL,
    workspace_id text NOT NULL,
    payload jsonb NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    receipt jsonb,
    PRIMARY KEY (kind, ref)
);
CREATE INDEX IF NOT EXISTS audit_anchor_jobs_ready ON audit_anchor_jobs (next_attempt_at)
    WHERE receipt IS NULL;
CREATE TABLE IF NOT EXISTS answer_reports (
    query_id uuid PRIMARY KEY REFERENCES rag_query_audit(query_id),
    workspace_id text NOT NULL,
    reason text NOT NULL,
    reported_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS shared_context jsonb;
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS review_status text NOT NULL DEFAULT 'OPEN';
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS review_note text NOT NULL DEFAULT '';
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS correction_case jsonb NOT NULL DEFAULT '{}';
ALTER TABLE answer_reports ADD COLUMN IF NOT EXISTS case_revision int NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS correction_case_events (
    event_id uuid PRIMARY KEY,
    query_id uuid NOT NULL REFERENCES answer_reports(query_id),
    revision int NOT NULL,
    evidence jsonb NOT NULL,
    fabric_tx_id text,
    UNIQUE (query_id, revision)
);
CREATE INDEX IF NOT EXISTS answer_reports_by_workspace ON answer_reports (workspace_id, reported_at DESC);
CREATE TABLE IF NOT EXISTS conversations (
    id uuid PRIMARY KEY,
    owner_user_id text NOT NULL REFERENCES chat_users(user_id),
    workspace_id text NOT NULL,
    title text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_by_owner
    ON conversations (owner_user_id, workspace_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS conversation_turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    question text NOT NULL,
    response jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS conversation_turns_by_conversation
    ON conversation_turns (conversation_id, id);
"""


def password_digest(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2).hex()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{password_digest(password, salt)}"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class HistoryStore:
    database_error = psycopg.Error

    def __init__(self, dsn: str):
        self.dsn = dsn

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)

    def ping(self) -> bool:
        with self.connect() as db:
            return db.execute("SELECT 1").fetchone() is not None

    def initialize(self):
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(493872604)")
            db.execute(SCHEMA)
            db.execute("""
                INSERT INTO audit_anchor_jobs (kind, ref, workspace_id, payload)
                SELECT 'case', e.event_id::text, r.workspace_id, jsonb_build_object('query_id', r.query_id)
                FROM correction_case_events e JOIN answer_reports r USING (query_id)
                WHERE e.fabric_tx_id IS NULL
                ON CONFLICT (kind, ref) DO NOTHING
            """)

    def save_upload(self, workspace_id: str, doc_id: str, version: str, filename: str, scan_verdict: str):
        with self.connect() as db:
            db.execute("""
                INSERT INTO document_uploads VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (workspace_id, doc_id, version) DO NOTHING
            """, (workspace_id, doc_id, version, filename, scan_verdict))

    def workspace_uploads(self, workspace_id: str) -> dict:
        with self.connect() as db:
            rows = db.execute("""
                SELECT doc_id, version, filename, scan_verdict FROM document_uploads WHERE workspace_id = %s
            """, (workspace_id,)).fetchall()
        return {(row["doc_id"], row["version"]): row for row in rows}

    def set_password(self, user_id: str, password: str, *, system_admin: bool = False):
        digest = hash_password(password)
        with self.connect() as db:
            db.execute("""
                INSERT INTO chat_users (user_id, password_hash, is_system_admin) VALUES (%s, %s, %s)
                ON CONFLICT (user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                    is_system_admin = chat_users.is_system_admin OR EXCLUDED.is_system_admin
            """, (user_id, digest, system_admin))
            db.execute("DELETE FROM chat_sessions WHERE user_id = %s", (user_id,))

    def is_system_admin(self, user_id: str) -> bool:
        with self.connect() as db:
            return db.execute(
                "SELECT 1 FROM chat_users WHERE user_id = %s AND is_system_admin AND is_active", (user_id,)
            ).fetchone() is not None

    def account_ids(self) -> list[str]:
        with self.connect() as db:
            return [row["user_id"] for row in db.execute("SELECT user_id FROM chat_users WHERE is_active ORDER BY user_id")]

    def list_accounts(self) -> list[dict]:
        with self.connect() as db:
            return db.execute("""
                SELECT user_id, is_system_admin, is_workspace_manager, is_active FROM chat_users ORDER BY user_id
            """).fetchall()

    def create_account(self, user_id: str, password: str, is_workspace_manager: bool = False) -> dict | None:
        digest = hash_password(password)
        with self.connect() as db:
            return db.execute("""
                INSERT INTO chat_users (user_id, password_hash, is_workspace_manager) VALUES (%s, %s, %s)
                ON CONFLICT (user_id) DO NOTHING
                RETURNING user_id, is_system_admin, is_workspace_manager, is_active
            """, (user_id, digest, is_workspace_manager)).fetchone()

    def set_account_active(self, user_id: str, is_active: bool) -> dict | None:
        with self.connect() as db:
            account = db.execute("""
                UPDATE chat_users SET is_active = %s WHERE user_id = %s AND NOT is_system_admin
                RETURNING user_id, is_system_admin, is_workspace_manager, is_active
            """, (is_active, user_id)).fetchone()
            if account is not None and not is_active:
                db.execute("DELETE FROM chat_sessions WHERE user_id = %s", (user_id,))
            return account

    def login(self, user_id: str, password: str) -> str | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT password_hash FROM chat_users WHERE user_id = %s AND is_active FOR SHARE", (user_id,)
            ).fetchone()
            salt, expected = row["password_hash"].split(":") if row else ("00" * 16, "00" * 64)
            valid = hmac.compare_digest(password_digest(password, bytes.fromhex(salt)), expected)
            if not row or not valid:
                return None
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM chat_sessions WHERE user_id = %s AND expires_at <= now()", (user_id,))
            db.execute("""
                INSERT INTO chat_sessions VALUES (%s, %s, now() + interval '12 hours')
            """, (token_digest(token), user_id))
            return token

    def get_user(self, token: str | None) -> str | None:
        if not token:
            return None
        with self.connect() as db:
            row = db.execute("""
                SELECT session.user_id FROM chat_sessions session
                JOIN chat_users account ON account.user_id = session.user_id
                WHERE session.token_hash = %s AND session.expires_at > now() AND account.is_active
            """, (token_digest(token),)).fetchone()
        return row["user_id"] if row else None

    def logout(self, token: str | None):
        if token:
            with self.connect() as db:
                db.execute("DELETE FROM chat_sessions WHERE token_hash = %s", (token_digest(token),))

    def claim_audit_nonce(self, auditor_id: str, nonce: str) -> bool:
        with self.connect() as db:
            return db.execute("""
                INSERT INTO audit_challenges (auditor_id, nonce) VALUES (%s, %s)
                ON CONFLICT DO NOTHING RETURNING nonce
            """, (auditor_id, nonce)).fetchone() is not None

    def record_activity(self, user_id, workspace_id, action, target, result, tx_id=None):
        with self.connect() as db:
            db.execute("""
                INSERT INTO account_activity (user_id, workspace_id, action, target, result, tx_id)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (user_id, workspace_id, action, target, result, tx_id))

    def activity(self, user_id, workspace_ids, chat_workspace_ids, is_admin, workspace, action):
        scope = """
            WITH visible AS (
                SELECT workspace_id, action, target, result, tx_id, occurred_at, NULL::uuid AS conversation_id
                FROM account_activity WHERE user_id = %s
                  AND (workspace_id = ANY(%s) OR (workspace_id IS NULL AND %s))
                UNION ALL
                SELECT workspace_id, 'conversation', title, 'saved', NULL, updated_at, id
                FROM conversations WHERE owner_user_id = %s AND workspace_id = ANY(%s)
            ), scoped AS (
                SELECT * FROM visible WHERE %s = 'all'
                    OR (%s = 'administration' AND workspace_id IS NULL) OR workspace_id = %s
            )
        """
        params = (user_id, workspace_ids, is_admin, user_id, chat_workspace_ids, workspace, workspace, workspace)
        with self.connect() as db:
            counts = db.execute(scope + "SELECT action, count(*) AS count FROM scoped GROUP BY action", params).fetchall()
            entries = db.execute(scope + """
                SELECT * FROM scoped WHERE %s = 'all' OR action = %s
                ORDER BY occurred_at DESC, action, target LIMIT 100
            """, (*params, action, action)).fetchall()
        return {"counts": counts, "entries": entries}

    def reader_statistics(self, user_id, workspace_ids, period_start, week_start, week_end, now):
        scope = """
            FROM conversations c JOIN conversation_turns t ON t.conversation_id = c.id
            WHERE c.owner_user_id = %s AND c.workspace_id = ANY(%s)
        """
        params = (user_id, workspace_ids)
        recorded = """
            FROM conversations c JOIN conversation_turns t ON t.conversation_id = c.id
            JOIN rag_query_audit q ON q.workspace_id = c.workspace_id
                AND q.query_id = (t.response->>'query_id')::uuid
            WHERE c.owner_user_id = %s AND c.workspace_id = ANY(%s)
        """
        timestamp = "(q.evidence->>'recorded_at')::timestamptz"
        with self.connect() as db:
            totals = db.execute("""
                SELECT count(*) AS questions, count(DISTINCT c.id) AS conversations
            """ + scope, params).fetchone()
            weeks = db.execute(f"""
                SELECT date_trunc('week', {timestamp} AT TIME ZONE 'UTC')::date AS week, count(*) AS count
            """ + recorded + f" AND {timestamp} >= %s AND {timestamp} < %s GROUP BY 1 ORDER BY 1",
                (*params, period_start, now)).fetchall()
            conversations = db.execute(f"""
                SELECT c.id, c.workspace_id, c.title, count(*) AS questions, max({timestamp}) AS last_question
            """ + recorded + f""" AND {timestamp} >= %s AND {timestamp} < %s
                GROUP BY c.id ORDER BY last_question DESC, c.id LIMIT 100
            """, (*params, week_start, week_end)).fetchall()
            reports = db.execute("""
                SELECT DISTINCT r.query_id, r.workspace_id, r.reported_at, r.reason,
                       r.review_status AS report_status, r.correction_case,
                       c.id AS conversation_id, c.title
                FROM conversations c JOIN conversation_turns t ON t.conversation_id = c.id
                JOIN answer_reports r ON r.workspace_id = c.workspace_id
                    AND r.query_id = (t.response->>'query_id')::uuid
                WHERE c.owner_user_id = %s AND c.workspace_id = ANY(%s)
                ORDER BY r.reported_at DESC, r.query_id LIMIT 100
            """, params).fetchall()
        return {"totals": totals, "weeks": weeks, "conversations": conversations, "reports": reports,
                "period_start": period_start.date(), "selected_week": week_start.date()}

    def activity_case_receipts(self, workspace_id, query_id, actor):
        with self.connect() as db:
            return db.execute("""
                SELECT e.evidence->>'action' AS action, e.evidence->>'occurred_at' AS occurred_at,
                       e.fabric_tx_id, e.evidence
                FROM correction_case_events e JOIN answer_reports r USING (query_id)
                WHERE r.workspace_id = %s AND e.query_id = %s
                  AND e.evidence->>'actor_id' = %s
            """, (workspace_id, query_id, actor)).fetchall()

    def admin_activity_summary(self, user_id, start, selected, selected_end, now, action):
        scope = """
            WHERE user_id = %s AND workspace_id IS NULL
              AND action IN ('account_created', 'account_status', 'workspace_created', 'workspace_access_changed')
              AND occurred_at >= %s AND occurred_at < %s
              AND (%s = 'all' OR action = %s)
        """
        with self.connect() as db:
            buckets = db.execute("""
                SELECT date_trunc('week', occurred_at AT TIME ZONE 'UTC')::date AS week,
                       action, count(*) AS count
                FROM account_activity
            """ + scope + " GROUP BY 1, 2 ORDER BY 1, 2", (user_id, start, now, action, action)).fetchall()
            entries = db.execute("""
                SELECT action, target, result, tx_id, occurred_at
                FROM account_activity
            """ + scope + " ORDER BY occurred_at DESC, id DESC LIMIT 100",
                (user_id, selected, min(selected_end, now), action, action),
            ).fetchall()
        return {"period_start": start.date(), "selected_week": selected.date(), "as_of": now,
                "buckets": buckets, "entries": entries}

    def list_conversations(self, user_id: str, workspace_id: str) -> list[dict]:
        with self.connect() as db:
            return db.execute("""
                SELECT id, title FROM conversations
                WHERE owner_user_id = %s AND workspace_id = %s
                ORDER BY updated_at DESC, id DESC
            """, (user_id, workspace_id)).fetchall()

    def owns_conversation(self, user_id: str, workspace_id: str, conversation_id: UUID) -> bool:
        with self.connect() as db:
            return db.execute("""
                SELECT 1 FROM conversations WHERE owner_user_id = %s AND workspace_id = %s AND id = %s
            """, (user_id, workspace_id, conversation_id)).fetchone() is not None

    def get_conversation(self, user_id: str, workspace_id: str, conversation_id: UUID) -> dict | None:
        with self.connect() as db:
            return db.execute("""
                SELECT c.id, c.title, COALESCE(jsonb_agg(
                    jsonb_build_object(
                        'id', t.id, 'question', t.question, 'answer',
                        t.response || jsonb_build_object('reported', r.query_id IS NOT NULL,
                            'report_status', r.review_status, 'correction_case', r.correction_case)
                    ) ORDER BY t.id
                ) FILTER (WHERE t.id IS NOT NULL), '[]'::jsonb) AS turns
                FROM conversations c LEFT JOIN conversation_turns t ON t.conversation_id = c.id
                LEFT JOIN answer_reports r ON r.workspace_id = c.workspace_id
                    AND r.query_id = (t.response->>'query_id')::uuid
                WHERE c.owner_user_id = %s AND c.workspace_id = %s AND c.id = %s
                GROUP BY c.id, c.title
            """, (user_id, workspace_id, conversation_id)).fetchone()

    def conversation_report_statuses(self, user_id, workspace_id, conversation_id):
        with self.connect() as db:
            return db.execute("""
                SELECT DISTINCT r.query_id, r.review_status AS report_status, r.correction_case
                FROM conversations c JOIN conversation_turns t ON t.conversation_id = c.id
                JOIN answer_reports r ON r.workspace_id = c.workspace_id
                    AND r.query_id = (t.response->>'query_id')::uuid
                WHERE c.owner_user_id = %s AND c.workspace_id = %s AND c.id = %s
            """, (user_id, workspace_id, conversation_id)).fetchall()

    @staticmethod
    def _queue_anchor(db, kind, ref, workspace_id, payload):
        db.execute("""
            INSERT INTO audit_anchor_jobs (kind, ref, workspace_id, payload)
            VALUES (%s, %s, %s, %s) ON CONFLICT (kind, ref) DO NOTHING
        """, (kind, ref, workspace_id, Jsonb(payload)))

    def queue_anchor(self, kind, ref, workspace_id, payload):
        with self.connect() as db:
            self._queue_anchor(db, kind, ref, workspace_id, payload)

    def queue_existing_query_anchors(self):
        with self.connect() as db:
            rows = db.execute("""
                SELECT audit.query_id, audit.workspace_id, audit.evidence FROM rag_query_audit audit
                WHERE audit.evidence->>'status' = 'ANSWERED' AND NOT EXISTS (
                    SELECT 1 FROM audit_anchor_jobs job WHERE job.kind = 'query' AND job.ref = audit.query_id::text
                )
            """).fetchall()
            for row in rows:
                self._queue_anchor(db, "query", str(row["query_id"]), row["workspace_id"],
                                   self._query_anchor_payload(row["evidence"]))
            return len(rows)

    @staticmethod
    def _query_anchor_payload(evidence):
        return {"log_sha256": hashlib.sha256(canonical_bytes(evidence)).hexdigest()}

    def get_anchor_job(self, kind, ref, workspace_id):
        with self.connect() as db:
            return db.execute("""
                SELECT payload, receipt FROM audit_anchor_jobs WHERE kind = %s AND ref = %s AND workspace_id = %s
            """, (kind, ref, workspace_id)).fetchone()

    def claim_anchor_job(self):
        with self.connect() as db:
            return db.execute("""
                WITH ready AS (
                    SELECT kind, ref FROM audit_anchor_jobs
                    WHERE receipt IS NULL AND next_attempt_at <= now()
                    ORDER BY next_attempt_at, ref LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                UPDATE audit_anchor_jobs job SET attempts = attempts + 1,
                    next_attempt_at = now() + interval '5 minutes'
                FROM ready WHERE job.kind = ready.kind AND job.ref = ready.ref
                RETURNING job.*
            """).fetchone()

    def finish_anchor_job(self, job, receipt):
        with self.connect() as db:
            db.execute("""
                UPDATE audit_anchor_jobs
                SET receipt = %s, next_attempt_at = now() + make_interval(secs => %s)
                WHERE kind = %s AND ref = %s AND attempts = %s AND receipt IS NULL
            """, (Jsonb(receipt) if receipt is not None else None,
                  min(300, 2 ** min(job["attempts"], 9)), job["kind"], job["ref"], job["attempts"]))

    @staticmethod
    def _insert_query_audit(db, workspace_id: str, evidence: dict):
        db.execute("""
            INSERT INTO rag_query_audit (query_id, workspace_id, evidence) VALUES (%s, %s, %s)
        """, (evidence["query_id"], workspace_id, Jsonb(evidence)))
        if evidence.get("status") == "ANSWERED":
            HistoryStore._queue_anchor(db, "query", str(evidence["query_id"]), workspace_id,
                                       HistoryStore._query_anchor_payload(evidence))

    def save_query_audit(self, workspace_id: str, evidence: dict):
        with self.connect() as db:
            self._insert_query_audit(db, workspace_id, evidence)

    def report_answer(self, workspace_id: str, user_id: str, query_id: UUID, reason: str, share_context: bool = False) -> str:
        with self.connect() as db:
            eligible = db.execute("""
                SELECT 1 FROM rag_query_audit WHERE query_id = %s AND workspace_id = %s
                  AND evidence->>'user_id' = %s AND evidence->>'status' = 'ANSWERED'
            """, (query_id, workspace_id, user_id)).fetchone()
            if not eligible:
                return "missing"
            context = None
            if share_context:
                turn = db.execute("""
                    SELECT t.question, t.response
                    FROM conversation_turns t JOIN conversations c ON c.id = t.conversation_id
                    WHERE c.workspace_id = %s AND c.owner_user_id = %s
                      AND t.response->>'query_id' = %s AND t.response->>'status' = 'ANSWERED'
                    LIMIT 1
                """, (workspace_id, user_id, str(query_id))).fetchone()
                if turn is None:
                    return "context_unavailable"
                response = turn["response"]
                context = {
                    "question": turn["question"][:500],
                    "answer": response["answer"][:1500],
                    "sources": [{
                        "label": source["label"], "doc_id": source["doc_id"], "version": source["version"],
                        "chunk_id": source["chunk_id"], "page": source.get("page"),
                        "excerpt": source.get("excerpt", "")[:350],
                    } for source in response.get("sources", [])],
                }
            row = db.execute("""
                INSERT INTO answer_reports (query_id, workspace_id, reason, shared_context) VALUES (%s, %s, %s, %s)
                ON CONFLICT (query_id) DO NOTHING RETURNING query_id
            """, (query_id, workspace_id, reason, Jsonb(context) if context is not None else None)).fetchone()
            return "reported" if row else "already_reported"

    def list_answer_reports(self, workspace_id: str, doc_id: str | None, version: str | None) -> list[dict]:
        with self.connect() as db:
            return db.execute("""
                SELECT report.query_id, report.reason, report.reported_at, report.review_status, report.review_note, report.reviewed_at, report.correction_case, report.case_revision, audit.evidence->'cited_sources' AS sources
                FROM answer_reports report JOIN rag_query_audit audit USING (query_id, workspace_id)
                WHERE report.workspace_id = %s AND (%s::text IS NULL OR EXISTS (
                    SELECT 1 FROM jsonb_array_elements(COALESCE(audit.evidence->'cited_sources', '[]')) source
                    WHERE source->>'doc_id' = %s AND source->>'version' = %s
                ))
                ORDER BY report.reported_at DESC LIMIT 100
            """, (workspace_id, doc_id, doc_id, version)).fetchall()

    def get_correction_case(self, workspace_id, query_id):
        with self.connect() as db:
            row = db.execute("""
                SELECT r.query_id, r.correction_case, r.case_revision, r.review_status,
                    r.reason, r.reported_at, r.shared_context,
                    q.evidence->'cited_sources' AS sources,
                    q.evidence->'chunks_sent_to_llm' AS used_chunks
                FROM answer_reports r JOIN rag_query_audit q USING (query_id, workspace_id)
                WHERE r.workspace_id = %s AND r.query_id = %s
            """, (workspace_id, query_id)).fetchone()
            if row:
                row["events"] = db.execute("""
                    SELECT evidence, fabric_tx_id FROM correction_case_events WHERE query_id = %s ORDER BY revision
                """, (query_id,)).fetchall()
            return row

    def linked_correction_ids(self, workspace_id, doc_id, version):
        with self.connect() as db:
            return [row["query_id"] for row in db.execute("""
                SELECT query_id FROM answer_reports
                WHERE workspace_id = %s AND correction_case->>'status' = 'VERSION_LINKED'
                  AND correction_case->>'doc_id' = %s AND correction_case->>'corrected_version' = %s
            """, (workspace_id, doc_id, version)).fetchall()]

    def assigned_corrections(self, workspace_id, assignee):
        with self.connect() as db:
            return db.execute("""
                SELECT query_id, correction_case - 'closure_note' AS correction_case
                FROM answer_reports WHERE workspace_id = %s AND correction_case->>'assignee' = %s
                ORDER BY reported_at DESC LIMIT 100
            """, (workspace_id, assignee)).fetchall()

    def save_case_transition(self, workspace_id, query_id, revision, state, evidence):
        with self.connect() as db:
            updated = db.execute("""
                UPDATE answer_reports SET correction_case = %s, case_revision = case_revision + 1,
                    review_status = 'UNDER_REVIEW', reviewed_at = now()
                WHERE workspace_id = %s AND query_id = %s AND case_revision = %s AND review_status <> 'RESOLVED'
                RETURNING query_id
            """, (Jsonb(state), workspace_id, query_id, revision)).fetchone()
            if not updated:
                return False
            db.execute("""
                INSERT INTO correction_case_events (event_id, query_id, revision, evidence)
                VALUES (%s, %s, %s, %s)
            """, (evidence["event_id"], query_id, revision + 1, Jsonb(evidence)))
            self._queue_anchor(db, "case", evidence["event_id"], workspace_id, {"query_id": str(query_id)})
            return True

    def confirm_case_anchor(self, query_id, event_id, tx_id, closure=False):
        with self.connect() as db:
            db.execute("""
                UPDATE correction_case_events SET fabric_tx_id = %s WHERE event_id = %s AND query_id = %s
            """, (tx_id, event_id, query_id))
            if closure:
                db.execute("""
                    UPDATE answer_reports SET review_status = 'RESOLVED',
                        correction_case = correction_case || '{"status":"RESOLVED"}'::jsonb
                    WHERE query_id = %s AND correction_case->>'status' = 'CLOSURE_PENDING'
                """, (query_id,))

    def report_alerts(self, workspace_id: str | None = None) -> list[dict]:
        with self.connect() as db:
            return db.execute("""
                WITH cited AS (
                    SELECT DISTINCT r.workspace_id, r.query_id, r.reported_at,
                        r.review_status <> 'RESOLVED'
                            AND COALESCE(r.correction_case->>'status', '') NOT IN ('CORRECTED', 'RESOLVED') AS unresolved,
                        source->>'doc_id' AS doc_id, source->>'version' AS version
                    FROM answer_reports r JOIN rag_query_audit q USING (query_id, workspace_id)
                    CROSS JOIN LATERAL jsonb_array_elements(COALESCE(q.evidence->'cited_sources', '[]')) source
                    WHERE r.reported_at >= now() - interval '7 days' AND r.workspace_id = COALESCE(%s, r.workspace_id)
                )
                SELECT workspace_id, doc_id, version, count(*) AS report_count,
                    count(*) FILTER (WHERE unresolved) AS unresolved_count,
                    min(reported_at) FILTER (WHERE unresolved) AS oldest_unresolved,
                    min(reported_at) FILTER (WHERE unresolved) < now() - interval '48 hours' AS escalated
                FROM cited WHERE doc_id IS NOT NULL AND version IS NOT NULL
                GROUP BY workspace_id, doc_id, version
                HAVING count(*) >= 3 AND bool_or(unresolved)
                ORDER BY unresolved_count DESC, workspace_id, doc_id, version
            """, (workspace_id,)).fetchall()

    def audit_report_records(self, workspace_id, period, limit, *, incidents=False):
        if incidents:
            query = """
                SELECT query_id, correction_case FROM answer_reports
                WHERE workspace_id = %s
                  AND (%s::date IS NULL OR (reported_at AT TIME ZONE 'UTC')::date >= %s::date)
                  AND (%s::date IS NULL OR (reported_at AT TIME ZONE 'UTC')::date <= %s::date)
                ORDER BY reported_at DESC, query_id LIMIT %s
            """
        else:
            query = """
                SELECT query_id, evidence FROM rag_query_audit
                WHERE workspace_id = %s
                  AND (%s::text IS NULL OR left(evidence->>'recorded_at', 10) >= %s)
                  AND (%s::text IS NULL OR left(evidence->>'recorded_at', 10) <= %s)
                ORDER BY evidence->>'recorded_at' DESC, query_id LIMIT %s
            """
        with self.connect() as db:
            start, end = period["start"], period["end"]
            return db.execute(query, (workspace_id, start, start, end, end, limit)).fetchall()

    def get_query_audit(self, workspace_id: str, query_id: UUID) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT evidence FROM rag_query_audit WHERE workspace_id = %s AND query_id = %s
            """, (workspace_id, query_id)).fetchone()
        return row["evidence"] if row else None

    def append(self, user_id: str, workspace_id: str, conversation_id: UUID | None, question: str, response: dict,
               *, audit_evidence: dict | None = None) -> UUID | None:
        with self.connect() as db:
            if conversation_id is None:
                conversation_id = uuid4()
                db.execute("""
                    INSERT INTO conversations (id, owner_user_id, workspace_id, title)
                    VALUES (%s, %s, %s, %s)
                """, (conversation_id, user_id, workspace_id, question[:100]))
            elif not db.execute("""
                UPDATE conversations SET updated_at = now()
                WHERE id = %s AND owner_user_id = %s AND workspace_id = %s RETURNING id
            """, (conversation_id, user_id, workspace_id)).fetchone():
                return None
            db.execute("""
                INSERT INTO conversation_turns (conversation_id, question, response) VALUES (%s, %s, %s)
            """, (conversation_id, question, Jsonb(response)))
            if audit_evidence is not None:
                self._insert_query_audit(db, workspace_id, audit_evidence)
            return conversation_id
