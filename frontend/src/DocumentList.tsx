import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Download, FileText, LoaderCircle } from 'lucide-react';
import { WorkspaceDialog } from './WorkspaceDialog';
import { Documents } from './Documents';

export type DocumentRecord = {
  doc_id: string;
  version: string;
  status: string;
  created_at: string;
  filename: string | null;
  author_id: string;
  scan_verdict: string | null;
};

export type DocumentVersion = DocumentRecord & {
  is_current: boolean;
  ipfs_cid: string;
  sha256_hash: string;
  merkle_root: string;
  validator_id: string;
  validation_timestamp: string;
  validation_comment: string;
};

export const statusLabels: Record<string, string> = {
  PENDING: 'Pending review',
  APPROVED: 'Approved',
  REJECTED: 'Rejected',
  REVOKED: 'Revoked',
  SUPERSEDED: 'Superseded',
};
const scanLabels: Record<string, string> = {
  CLEAN: 'Clean',
  SUSPICIOUS: 'Suspicious',
  CRITICAL: 'Critical',
};

function DocumentStatus({ status, label }: { status: string; label?: string }) {
  return <span className={`table-status table-status-${status.toLowerCase()}`}>{label ?? statusLabels[status] ?? 'Unknown status'}</span>;
}

function documentError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'Your role does not allow this decision, or the document needs a different reviewer.';
  if (status === 409) return 'The document is no longer pending or the supplied file name does not match the registered manifest.';
  if (status === 422) return 'Check the file name and review comment.';
  return 'This request failed. Check that ChainRAG and the Fabric gateway are running.';
}

function RevokeVersion({ endpoint, version, onBusy, onRevoked }: {
  endpoint: string;
  version: string;
  onBusy: (busy: boolean) => void;
  onRevoked: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function revoke(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!reason.trim() || pending) return;
    setPending(true);
    onBusy(true);
    setError('');
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: reason.trim(), expected_version: version }),
      });
      if (response.status === 409) throw new Error('The active version has changed. Reopen the version history and try again.');
      if (!response.ok) throw new Error(documentError(response.status));
      const result = await response.json();
      if (result.status !== 'REVOKED') throw new Error('Fabric did not confirm the revocation.');
      onRevoked();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Revocation could not be completed.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  return <div className="version-upload">
    {open ? <form className="upload-form" onSubmit={revoke}>
      <p>Revoking version {version} removes it from future chat answers.</p>
      <label>Revocation reason
        <textarea rows={3} maxLength={1000} required value={reason} disabled={pending}
          onChange={(event) => setReason(event.target.value)} />
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="review-actions">
        <button type="submit" className="outline-button revoke-action" disabled={pending || !reason.trim()}>
          {pending ? 'Revoking…' : 'Confirm revocation'}
        </button>
        <button type="button" className="outline-button" disabled={pending} onClick={() => { setOpen(false); setError(''); setReason(''); }}>Cancel</button>
      </div>
    </form> : <button type="button" className="outline-button revoke-action" onClick={() => setOpen(true)}>Revoke active version</button>}
  </div>;
}

function VersionHistory({ endpoint, document, revision, workspace, canUploadVersion, canRevoke, onBusy, onChanged, onClose }: {
  endpoint: string;
  document: DocumentRecord;
  revision: number;
  workspace: string;
  canUploadVersion: boolean;
  canRevoke: boolean;
  onChanged: () => void;
  onBusy: (busy: boolean) => void;
  onClose: () => void;
}) {
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [notice, setNotice] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [versions, setVersions] = useState<DocumentVersion[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setVersions(null);
    setError('');
    fetch(endpoint, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(documentError(response.status));
        return response.json();
      })
      .then((items: DocumentVersion[]) => {
        if (!Array.isArray(items)) throw new Error('The backend returned an invalid version list.');
        if (!controller.signal.aborted) setVersions(items);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [endpoint, revision, refresh]);

  const activeVersion = versions?.find((item) => item.is_current && item.status === 'APPROVED');

  return <section className="review-form version-history" aria-label="Version history">
    <div className="version-heading">
      <div>
        <h3>Version history</h3>
        {document.filename && <p className="source-meta">{document.filename}</p>}
        <p className="source-meta">Document ID <code>{document.doc_id}</code></p>
      </div>
      <button type="button" className="outline-button" disabled={uploading || revoking} onClick={onClose}>Close</button>
    </div>
    {notice && <p className="decision-notice" role="status">{notice}</p>}
    {error ? <p className="error" role="alert">{error}</p>
      : versions === null ? <p className="waiting" role="status"><LoaderCircle size={16} /> Loading versions…</p>
      : versions.length === 0 ? <p className="list-empty">No versions found.</p>
      : <ul className="document-rows">{versions.map((version) => (
        <li className="version-row" key={version.version}>
          <div className="version-heading">
            <strong>Version {version.version}</strong>
            <DocumentStatus status={version.status} label={version.is_current && version.status === 'APPROVED' ? 'Active in chat' : undefined} />
          </div>
          <p className="source-meta">{scanLabels[version.scan_verdict ?? ''] ?? 'Scan verdict unavailable'}
            {version.author_id && ` · Submitted by ${version.author_id}`}</p>
          {version.validation_comment && <p className="version-comment">{version.validation_comment}</p>}
          <details>
            <summary>Ledger details</summary>
            <dl className="version-evidence">
              <div><dt>Registered</dt><dd>{version.created_at}</dd></div>
              {version.validator_id && <div><dt>Reviewer</dt><dd>{version.validator_id}</dd></div>}
              {version.validation_timestamp && <div><dt>Decision recorded</dt><dd>{version.validation_timestamp}</dd></div>}
              <div><dt>IPFS CID</dt><dd><code>{version.ipfs_cid}</code></dd></div>
              <div><dt>SHA-256</dt><dd><code>{version.sha256_hash}</code></dd></div>
              {version.merkle_root && <div><dt>Merkle root</dt><dd><code>{version.merkle_root}</code></dd></div>}
            </dl>
          </details>
        </li>
      ))}</ul>}
    {canRevoke && activeVersion && <RevokeVersion key={activeVersion.version}
      endpoint={`/api/workspaces/${encodeURIComponent(workspace)}/documents/${encodeURIComponent(document.doc_id)}/revoke`}
      version={activeVersion.version} onBusy={(busy) => { setRevoking(busy); onBusy(busy); }}
      onRevoked={() => {
        setNotice(`Version ${activeVersion.version} revoked.`);
        setRefresh((value) => value + 1);
        onChanged();
      }} />}
    {canUploadVersion && (uploadOpen || (versions?.some((version) => version.is_current && ['APPROVED', 'REVOKED'].includes(version.status) && version.merkle_root && /^\d+$/.test(version.version)) &&
      !versions.some((version) => version.status === 'PENDING'))) && (
      <div className="version-upload">
        <button type="button" className="outline-button" disabled={uploading} onClick={() => setUploadOpen(!uploadOpen)}>
          {uploadOpen ? 'Close version upload' : 'New version'}
        </button>
        {uploadOpen && <Documents workspace={workspace} workspaceName={document.filename ?? document.doc_id} documentId={document.doc_id}
          onUploading={(busy) => { setUploading(busy); onBusy(busy); }} onUploaded={() => setRefresh((value) => value + 1)} />}
      </div>
    )}
  </section>;
}

export function DocumentList({ workspace, review = false, userId, revision, canUploadVersion = false, canRevoke = false, onBusy, onDecision }: {
  workspace: string;
  review?: boolean;
  canUploadVersion?: boolean;
  canRevoke?: boolean;
  userId?: string | null;
  revision: number;
  onBusy: (busy: boolean) => void;
  onDecision?: () => void;
}) {
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [versionBusy, setVersionBusy] = useState(false);
  const [viewed, setViewed] = useState<DocumentRecord | null>(null);
  const [selected, setSelected] = useState<DocumentRecord | null>(null);
  const [filename, setFilename] = useState('');
  const [comment, setComment] = useState('');
  const [pending, setPending] = useState(false);
  const [reload, setReload] = useState(0);
  const base = `/api/workspaces/${encodeURIComponent(workspace)}/documents`;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    fetch(review ? `${base}?pending_only=true` : base, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(documentError(response.status));
        return response.json();
      })
      .then((items: DocumentRecord[]) => {
        if (!controller.signal.aborted) setDocuments(items);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) { setError(failure.message); setDocuments([]); }
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [base, revision, reload, review]);

  function open(document: DocumentRecord) {
    setNotice('');
    setError('');
    setSelected(document);
    setFilename(document.filename ?? '');
    setComment('');
  }

  async function decide(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const action = button?.value;
    if (!selected || pending || (action !== 'approve' && action !== 'reject')) return;
    if (action === 'approve' && !filename.trim()) {
      setError('Enter the original file name, including its extension.');
      return;
    }
    if (action === 'reject' && !comment.trim()) {
      setError('Enter a reason for rejecting this document.');
      return;
    }
    setPending(true);
    onBusy(true);
    setError('');
    try {
      const documentPath = `${base}/${encodeURIComponent(selected.doc_id)}`;
      const endpoint = selected.version === '1' ? `${documentPath}/${action}`
        : `${documentPath}/versions/${encodeURIComponent(selected.version)}/${action}`;
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(action === 'approve'
          ? { filename: filename.trim(), comment: comment.trim() } : { comment: comment.trim() }),
      });
      if (!response.ok) throw new Error(documentError(response.status));
      const result = await response.json();
      const expected = action === 'approve' ? 'APPROVED' : 'REJECTED';
      if (result.status !== expected) throw new Error('Fabric did not confirm the decision.');
      setNotice(action === 'reject' ? (selected.version === '1' ? 'Document rejected.' : 'Version rejected.') : selected.version === '1' ? 'Document approved.' : 'Version activated.');
      setSelected(null);
      setReload((value) => value + 1);
      onDecision?.();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The review could not be saved.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const visible = review ? documents.filter((item) => item.status === 'PENDING') : documents;

  return (
    <section className="upload-card document-list" aria-label={review ? 'Review queue' : 'Workspace documents'}>
      <div className="upload-heading">
        <span className="source-icon"><FileText size={19} /></span>
        <div><h2>{review ? 'Pending reviews' : 'Workspace documents'}</h2></div>
      </div>
      {!loading && !error && <dl className="workspace-metrics" aria-label={review ? 'Review statistics' : 'Document statistics'}>
        {review ? <>
          <div className="metric-pending"><dt>Awaiting review</dt><dd>{visible.length}</dd></div>
          <div><dt>Needs another reviewer</dt><dd>{visible.filter(item => !item.author_id || item.author_id === userId).length}</dd></div>
        </> : <>
          <div><dt>Listed records</dt><dd>{visible.length}</dd></div>
          {['PENDING', 'APPROVED', 'REJECTED', 'REVOKED'].map(status => <div key={status} className={`metric-${status.toLowerCase()}`}>
            <dt>{statusLabels[status]}</dt><dd>{visible.filter(item => item.status === status).length}</dd>
          </div>)}
        </>}
      </dl>}
      {loading && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading documents…</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {error && !selected && <p className="error" role="alert">{error}</p>}
      {!loading && !error && visible.length === 0 && <p className="list-empty">{review ? 'No documents are waiting for review.' : 'No documents in this workspace yet.'}</p>}
      {!loading && visible.length > 0 && <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr>
          <th scope="col">Document</th><th scope="col">Version</th><th scope="col">Scan verdict</th>
          <th scope="col">Submitted by</th><th scope="col">Status</th><th scope="col" className="table-action">Actions</th>
        </tr></thead>
        <tbody>{visible.map(document => <tr key={`${document.doc_id}-${document.version}`}>
          <th scope="row"><strong>{document.filename ?? document.doc_id}</strong>
            {document.filename && <div className="source-meta"><code>{document.doc_id}</code></div>}</th>
          <td>{document.version}</td>
          <td>{document.scan_verdict ? <span className={`table-status table-status-${document.scan_verdict.toLowerCase()}`}>
            {scanLabels[document.scan_verdict] ?? 'Unknown'}
          </span> : <span className="source-meta">Unavailable</span>}</td>
          <td>{document.author_id || '—'}</td>
          <td><DocumentStatus status={document.status} /></td>
          <td className="table-action">{review ? (document.author_id === userId || !document.author_id
            ? <span className="table-status table-status-pending">Needs another reviewer</span>
            : <button className="outline-button" disabled={pending} onClick={() => open(document)}>Review</button>)
            : <button className="outline-button" disabled={versionBusy} onClick={() => setViewed(document)}
              aria-label={`View versions for ${document.filename ?? document.doc_id}`}>Versions</button>}</td>
        </tr>)}</tbody>
      </table></div>}
      {viewed && <WorkspaceDialog label="Version history" busy={versionBusy} onClose={() => setViewed(null)}>
        <VersionHistory key={viewed.doc_id} document={viewed} revision={revision}
          workspace={workspace} canUploadVersion={canUploadVersion} canRevoke={canRevoke}
          onBusy={(busy) => { setVersionBusy(busy); onBusy(busy); }}
          onChanged={() => setReload((value) => value + 1)}
          endpoint={`${base}/${encodeURIComponent(viewed.doc_id)}/versions`} onClose={() => setViewed(null)} />
      </WorkspaceDialog>}
      {selected && <WorkspaceDialog label="Review document" busy={pending} onClose={() => { setSelected(null); setError(''); }}>
        <form className="upload-form review-form" onSubmit={decide}>
        <h3>{selected.filename ?? selected.doc_id} · Version {selected.version}</h3>
        <a className="review-download" href={`${base}/${encodeURIComponent(selected.doc_id)}/file${selected.version === '1' ? '' : `?version=${encodeURIComponent(selected.version)}`}`} download><Download size={15} /> Download verified file</a>
        {!selected.filename && <label>Original file name
          <input value={filename} onChange={(event) => setFilename(event.target.value)} maxLength={255}
            disabled={pending} placeholder="example.txt" />
        </label>}
        <label>Review comment<textarea value={comment} onChange={(event) => setComment(event.target.value)}
          maxLength={1000} rows={3} disabled={pending} /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="review-actions">
          <button className="upload-submit" value="approve" type="submit" disabled={pending}>{pending ? 'Saving…' : selected.version === '1' ? 'Approve document' : 'Approve and activate'}</button>
          <button className="outline-button revoke-action" value="reject" type="submit" disabled={pending}>{selected.version === '1' ? 'Reject document' : 'Reject version'}</button>
          <button className="outline-button" type="button" disabled={pending} onClick={() => { setSelected(null); setError(''); }}>Cancel</button>
        </div>
        </form>
      </WorkspaceDialog>}
    </section>
  );
}
