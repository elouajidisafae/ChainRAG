import { useEffect, useState } from 'react';
import { ArrowRight, ClipboardList } from 'lucide-react';
import { reportReasons } from './reportReasons';
import { WorkspaceDialog } from './WorkspaceDialog';

type CaseState = {
  status?: string; owner?: string; assignee?: string; doc_id?: string; source_version?: number;
  corrected_version?: number; reviewer_id?: string | null; rejected_version?: number; request_note?: string; closure?: string; closure_note?: string; proof_query_id?: string;
};
type CaseDetails = {
  query_id: string;
  review_status?: string;
  can_take_ownership?: boolean;
  correction_case: CaseState;
  reason?: string;
  reported_at?: string;
  shared_context?: { question: string; answer: string } | null;
  sources?: { label?: string; doc_id: string; version: number; chunk_id?: string; name?: string | null;
    status_at_answer?: string | null; current_status?: string | null; page?: number | null; excerpt?: string | null }[];
  events?: { evidence: { event_id: string; action: string; actor_id: string; occurred_at: string }; fabric_tx_id: string | null }[];
};

export const caseStatusLabels: Record<string, string> = {
  OPEN: 'Open',
  UNDER_REVIEW: 'Under review',
  OWNED: 'Owned',
  CORRECTION_REQUESTED: 'Correction requested',
  VERSION_LINKED: 'Version linked · Awaiting approval',
  CORRECTED: 'Corrected',
  CLOSURE_PENDING: 'Closure pending',
  RESOLVED: 'Resolved',
};

const eventLabels: Record<string, string> = {
  TAKE_OWNERSHIP: 'Ownership taken',
  REQUEST_CORRECTION: 'Correction requested',
  LINK_VERSION: 'Version linked',
  VERSION_APPROVED: 'Corrected version approved',
  VERSION_REJECTED: 'Linked version rejected',
  CLOSE_UPDATED: 'Closed as source updated',
  CLOSE_REVOKED: 'Closed as source revoked',
  CLOSE_NO_ISSUE: 'Closed as no issue found',
};

export function CorrectionCase({ workspace, queryId, manager, userId, preferredSource, onBusy, onClose, onChanged }: {
  workspace: string; queryId: string; manager: boolean; userId?: string | null;
  preferredSource?: { doc_id: string; version: number };
  onBusy: (busy: boolean) => void; onClose: () => void; onChanged: () => void;
}) {
  const [details, setDetails] = useState<CaseDetails>();
  const [assignees, setAssignees] = useState<string[]>([]);
  const [chosenSource, setChosenSource] = useState<string>();
  const [assignee, setAssignee] = useState('');
  const [closingReport, setClosingReport] = useState(false);
  const [resolutionNote, setResolutionNote] = useState('');
  const [note, setNote] = useState('');
  const [version, setVersion] = useState('');
  const [proof, setProof] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const base = `/api/workspaces/${encodeURIComponent(workspace)}`;
  const url = `${base}/answer-reports/${encodeURIComponent(queryId)}`;

  const waiting = Boolean(details?.events?.some(event => !event.fabric_tx_id))
    || details?.correction_case.status === 'CLOSURE_PENDING';

  useEffect(() => {
    const controller = new AbortController();
    const load = () => fetch(url, { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('Could not load the correction case.');
      return response.json();
    }).then(value => { if (!controller.signal.aborted) setDetails(value); })
      .catch(() => { if (!controller.signal.aborted) setError('Could not load the correction case.'); });
    if (!pending) void load();
    const timer = waiting && !pending ? window.setInterval(load, 5000) : undefined;
    if (manager) {
      fetch(`${base}/members`, { signal: controller.signal }).then(response => response.ok ? response.json() : null)
        .then(directory => {
          if (!controller.signal.aborted && directory)
            setAssignees(directory.members.filter((member: { status: string; role: string }) =>
              member.status === 'ACTIVE' && member.role === 'Document Manager').map((member: { user_id: string }) => member.user_id));
        }).catch(() => {});
    }
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [url, base, manager, revision, waiting, pending]);

  const state = details?.correction_case;
  const preferredIndex = details?.sources?.findIndex(entry => entry.doc_id === preferredSource?.doc_id
    && entry.version === preferredSource?.version) ?? -1;
  const sourceIndex = chosenSource ?? String(Math.max(0, preferredIndex));
  const source = details?.sources?.[Number(sourceIndex)];
  const isOwner = manager && Boolean(state?.owner) && state?.owner === userId;
  const closed = details?.review_status === 'RESOLVED' || state?.status === 'RESOLVED';
  const canRequestCorrection = isOwner && state?.status === 'OWNED';
  const canVerifyCorrection = isOwner && !closed && state?.status === 'CORRECTED';
  const correctionApproved = state?.status === 'CORRECTED';
  const awaitingCorrection = state?.status === 'CORRECTION_REQUESTED';

  async function update(action: string, payload: Record<string, unknown> = {}) {
    if (pending) return;
    setError('');
    setPending(true);
    onBusy(true);
    try {
      const response = await fetch(url, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, ...payload }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not update the correction case.');
      if (result.correction_case) {
        setDetails(previous => previous && { ...previous, correction_case: result.correction_case, can_take_ownership: false });
      }

      setNote('');
      if (action === 'CLOSE_NO_ISSUE') {
        setClosingReport(false);
        setResolutionNote('');
      }
      setRevision(value => value + 1);
      onChanged();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not update the correction case.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  return <WorkspaceDialog label="Correction case" busy={pending} onClose={onClose}>
    <div className="version-heading"><div><h3>Correction case</h3><p className="source-meta case-query">Query ID <code>{queryId}</code></p></div>
      <div className="case-header-actions">
        {canRequestCorrection && !closingReport && <button className="upload-submit" disabled={pending}
          onClick={() => setClosingReport(true)}>No issue found</button>}
        <button className="outline-button" disabled={pending} onClick={onClose}>Close</button>
      </div>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {canRequestCorrection && closingReport && <form className="upload-form review-form case-form" onSubmit={event => {
      event.preventDefault();
      void update('CLOSE_NO_ISSUE', { note: resolutionNote });
    }}>
      <h4>No issue found</h4>
      <label>Reason shown to the reporter<textarea required rows={3} maxLength={1000}
        value={resolutionNote} disabled={pending} onChange={event => setResolutionNote(event.target.value)} /></label>
      <div className="review-actions">
        <button className="upload-submit" disabled={pending || !resolutionNote.trim()}>Confirm closure</button>
        <button type="button" className="outline-button" disabled={pending} onClick={() => setClosingReport(false)}>Cancel</button>
      </div>
    </form>}
    {!state && !error && <p role="status">Loading correction case…</p>}
    {state && <>
      <dl className="governance-facts">
        <div><dt>Status</dt><dd><span role="status" className={`table-status table-status-${closed || correctionApproved ? 'approved' : 'pending'}`}>
          {closed ? 'Resolved' : caseStatusLabels[state.status ?? ''] ?? 'Open'}</span></dd></div>
        {state.owner && <div><dt>Case owner</dt><dd>{state.owner}</dd></div>}
        {state.assignee && <div><dt>Assigned to</dt><dd>{state.assignee}</dd></div>}
        {state.doc_id && <div className="case-document"><dt>Document</dt><dd><code>{state.doc_id}</code><span>Version {state.source_version}</span></dd></div>}
        {state.corrected_version && <div><dt>Corrected version</dt><dd>{state.corrected_version}</dd></div>}
        {state.reviewer_id && <div><dt>Reviewed by</dt><dd>{state.reviewer_id}</dd></div>}
        {state.proof_query_id && <div className="case-document"><dt>Verification query</dt><dd><code>{state.proof_query_id}</code></dd></div>}
      </dl>
      {manager && <section className="report-case-context" aria-label="Report context">
        <div className="version-heading"><h4>Reported answer</h4>
          {details?.reported_at && <span className="source-meta">{new Date(details.reported_at).toLocaleString('en-GB')}</span>}</div>
        {details?.reason && <p className="source-meta">{reportReasons[details.reason] ?? details.reason}</p>}
        {details?.shared_context ? <div className="case-note">
          <p><strong>Question excerpt</strong></p><p>{details.shared_context.question}</p>
          <p><strong>Answer excerpt</strong></p><p>{details.shared_context.answer}</p>
        </div> : <p className="source-meta">Response preview unavailable.</p>}
        <h4>Cited sources</h4>
        {details?.sources?.length ? details.sources.map((entry, index) => <div className="case-note" key={index}>
          <strong>{entry.label ? `${entry.label} · ` : ''}{entry.name ?? entry.doc_id} · Version {entry.version}
            {entry.page != null ? ` · Page ${entry.page}` : ''}</strong>
          <p className="source-meta"><code>{entry.doc_id}</code></p>
          <p>At answer time: {entry.status_at_answer ?? 'Unavailable'} · In Fabric now: {entry.current_status ?? 'Unavailable'}</p>
          {entry.excerpt && <blockquote>{entry.excerpt}</blockquote>}
        </div>) : <p className="source-meta">No source identified.</p>}
      </section>}
      {state.request_note && <div className="case-note"><h4>Correction instructions</h4><p>{state.request_note}</p></div>}
      {state.closure_note && <div className="case-note"><h4>{state.closure === 'NO_ISSUE_FOUND' ? 'No issue found' : 'Closure note'}</h4><p>{state.closure_note}</p></div>}
      {awaitingCorrection && state.rejected_version && <p className="source-meta">
        Version {state.rejected_version} was rejected. Submit a new version to continue.
      </p>}
      {state.status === 'VERSION_LINKED' && <div className="case-notice" role="status"><ClipboardList size={19} aria-hidden="true" />
        <div><strong>Waiting for approval</strong><p>This version is linked and ready for a workspace manager to review.</p></div>
      </div>}
      {awaitingCorrection && <div className="case-notice" role="status"><ClipboardList size={19} aria-hidden="true" />
        <div><strong>{manager ? 'Waiting for the corrected version' : 'Correction assigned to you'}</strong>
          <p>{manager ? `${state.assignee} can now submit and link a new version.`
            : 'Submit a new version of this document, then link it below.'}</p></div>
      </div>}
      {manager && !closed && state.status !== 'CLOSURE_PENDING' && details?.can_take_ownership && <button className="upload-submit" disabled={pending} onClick={() => void update('TAKE_OWNERSHIP')}>Take ownership</button>}
      {canRequestCorrection && !closingReport && <form className="upload-form review-form case-form" onSubmit={event => {
        event.preventDefault();
        if (source) void update('REQUEST_CORRECTION', { doc_id: source.doc_id, version: source.version, assignee, note });
      }}>
        <h4>Assign the correction</h4>
        <label>Cited version<select className="workspace-select" value={sourceIndex} disabled={pending} onChange={event => setChosenSource(event.target.value)}>
          {details?.sources?.map((entry, index) => <option key={index} value={index}>{entry.name ?? entry.doc_id} · Version {entry.version}</option>)}
        </select></label>
        <label>Document Manager<select required className="workspace-select" value={assignee} disabled={pending} onChange={event => setAssignee(event.target.value)}>
          <option value="">Select an assignee</option>{assignees.map(user => <option key={user}>{user}</option>)}
        </select></label>
        <label>Correction instructions<textarea required rows={3} maxLength={1000} value={note} disabled={pending} onChange={event => setNote(event.target.value)} /></label>
        <button className="upload-submit" disabled={pending || !source || !assignee || !note.trim()}>
          Request a correction <ArrowRight size={15} />
        </button>
      </form>}
      {canVerifyCorrection && <form className="upload-form review-form case-form" onSubmit={event => {
        event.preventDefault();
        void update('CLOSE_UPDATED', { proof_query_id: proof.trim(), note });
      }}>
        <h4>Verify the corrected version</h4>
        <label>Anchored verification Query ID<input required value={proof} disabled={pending} onChange={event => setProof(event.target.value)} /></label>
        <label>Closure note<textarea required rows={3} maxLength={1000} value={note} disabled={pending} onChange={event => setNote(event.target.value)} /></label>
        <button className="upload-submit" disabled={pending || !proof.trim() || !note.trim()}>Close as source updated</button>
      </form>}
      {!manager && state.status === 'CORRECTION_REQUESTED' && <form className="upload-form review-form" onSubmit={event => {
        event.preventDefault(); void update('LINK_VERSION', { version: Number(version) });
      }}>
        <label>Version already submitted<input type="number" min={(state.source_version ?? 0) + 1}
          required value={version} onChange={event => setVersion(event.target.value)} /></label>
        <button className="upload-submit" disabled={pending || !version}>Link submitted version</button>
      </form>}
      {details?.events && details.events.length > 0 && <section className="role-history" aria-label="Case evidence">
        <h3>Case evidence</h3>
        <ol className="case-timeline">{details.events.map(event => <li key={event.evidence.event_id}>
          <div><strong>{eventLabels[event.evidence.action] ?? event.evidence.action}</strong>
            <p className="source-meta">{event.evidence.actor_id} · {new Date(event.evidence.occurred_at).toLocaleString('en-GB')}</p></div>
          {event.fabric_tx_id ? <div className="case-event-reference"><span className="table-status table-status-approved">Anchored in Fabric</span>
            <code>{event.fabric_tx_id}</code></div> : <span className="table-status table-status-pending">Pending anchor</span>}
        </li>)}</ol>
      </section>}
    </>}
  </WorkspaceDialog>;
}

export function CorrectionRequests({ workspace, onBusy, chart = false }: { workspace: string; onBusy: (busy: boolean) => void; chart?: boolean }) {
  const [requests, setRequests] = useState<CaseDetails[]>();
  const [error, setError] = useState(false);
  const [selected, setSelected] = useState('');
  const [filter, setFilter] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/workspaces/${encodeURIComponent(workspace)}/corrections`, { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('Could not load correction requests.');
      return response.json();
    }).then(result => { if (!controller.signal.aborted) setRequests(result); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [workspace, revision]);

  const counts = new Map<string, number>();
  for (const item of requests ?? []) {
    const status = item.correction_case.status ?? 'OPEN';
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
  const activeFilter = chart && counts.has(filter) ? filter : '';
  const visible = requests?.filter(item => !activeFilter || (item.correction_case.status ?? 'OPEN') === activeFilter);
  return <section className={chart ? 'upload-card document-list' : 'upload-card'} aria-labelledby="correction-requests">
    <div className="version-heading"><h2 id="correction-requests">Correction requests</h2>
      {requests?.some(item => item.correction_case.status === 'CORRECTION_REQUESTED') && <span className="table-status table-status-pending" role="status">
        {requests.filter(item => item.correction_case.status === 'CORRECTION_REQUESTED').length} awaiting correction
      </span>}</div>
    {error ? <p role="alert">Could not load correction requests.</p>
      : !requests ? <p role="status">Loading requests…</p>
      : requests.length === 0 ? <p className="source-meta">No assigned corrections.</p>
      : <>
        {chart && <div className="manager-report-chart" role="group" aria-label="Filter correction requests">
          {[...counts].map(([status, count]) => <button key={status} type="button" aria-pressed={activeFilter === status}
            onClick={() => setFilter(activeFilter === status ? '' : status)}>
            <span>{caseStatusLabels[status] ?? 'Open'}</span><strong>{count}</strong>
            <span className="manager-report-track" aria-hidden="true"><span
              className={['CORRECTED', 'RESOLVED'].includes(status) ? 'correction-completed' : undefined}
              style={{ width: 100 * count / requests.length + '%' }} /></span>
          </button>)}
        </div>}
        <ul className="document-rows">{visible?.map(item => <li key={item.query_id} className="document-row">
        <div><strong>{item.correction_case.doc_id}</strong><p className="source-meta">Version {item.correction_case.source_version}</p></div>
        <span className={`table-status table-status-${['CORRECTED', 'RESOLVED'].includes(item.correction_case.status ?? '') ? 'approved' : 'pending'}`}>
          {caseStatusLabels[item.correction_case.status ?? ''] ?? 'Open'}
        </span>
        <button className="outline-button" onClick={() => setSelected(item.query_id)}>Open case</button>
      </li>)}</ul></>}
    {selected && <CorrectionCase workspace={workspace} queryId={selected} manager={false} onBusy={onBusy}
      onClose={() => setSelected('')} onChanged={() => setRevision(value => value + 1)} />}
  </section>;
}
