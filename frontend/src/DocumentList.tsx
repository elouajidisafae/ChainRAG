import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Download, FileText, LoaderCircle } from 'lucide-react';

type DocumentRecord = {
  doc_id: string;
  version: string;
  status: string;
  created_at: string;
  filename: string | null;
  author_id: string;
  scan_verdict: string | null;
};

const statusLabels: Record<string, string> = {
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

function documentError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'Your role does not allow this decision, or the document needs a different reviewer.';
  if (status === 409) return 'The document is no longer pending or the supplied file name does not match the registered manifest.';
  if (status === 422) return 'Check the file name and review comment.';
  return 'This request failed. Check that ChainRAG and the Fabric gateway are running.';
}

export function DocumentList({ workspace, review = false, userId, revision, onBusy }: {
  workspace: string;
  review?: boolean;
  userId?: string | null;
  revision: number;
  onBusy: (busy: boolean) => void;
}) {
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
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
    fetch(base, { signal: controller.signal })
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
  }, [base, revision, reload]);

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
      const response = await fetch(`${base}/${encodeURIComponent(selected.doc_id)}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(action === 'approve'
          ? { filename: filename.trim(), comment: comment.trim() } : { comment: comment.trim() }),
      });
      if (!response.ok) throw new Error(documentError(response.status));
      const result = await response.json();
      const expected = action === 'approve' ? 'APPROVED' : 'REJECTED';
      if (result.status !== expected) throw new Error('Fabric did not confirm the decision.');
      setNotice(action === 'approve' ? 'Document approved.' : 'Document rejected.');
      setSelected(null);
      setReload((value) => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The review could not be saved.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const visible = review ? documents.filter((item) => item.status === 'PENDING' && item.version === '1') : documents;

  return (
    <section className="upload-card document-list" aria-label={review ? 'Review queue' : 'Workspace documents'}>
      <div className="upload-heading">
        <span className="source-icon"><FileText size={19} /></span>
        <div><h2>{review ? 'Pending reviews' : 'Workspace documents'}</h2></div>
      </div>
      {loading && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading documents…</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {!loading && !error && visible.length === 0 && <p className="list-empty">{review ? 'No documents are waiting for review.' : 'No documents in this workspace yet.'}</p>}
      {!loading && visible.length > 0 && <ul className="document-rows">
        {visible.map((document) => (
          <li className="document-row" key={document.doc_id}>
            <div><strong>{document.filename ?? document.doc_id}</strong>
              <p className="source-meta">Version {document.version} · {scanLabels[document.scan_verdict ?? ''] ?? 'Scan verdict unavailable'}</p></div>
            <span className={document.status === 'PENDING' ? 'pending-badge' : 'document-status'}>
              {statusLabels[document.status] ?? 'Unknown status'}
            </span>
            {review && (document.author_id === userId || !document.author_id
              ? <span className="document-status">Needs another reviewer</span>
              : <button className="outline-button" disabled={pending} onClick={() => open(document)}>Review</button>)}
          </li>
        ))}
      </ul>}
      {selected && <form className="upload-form review-form" onSubmit={decide}>
        <h3>{selected.filename ?? selected.doc_id}</h3>
        <a className="review-download" href={`${base}/${encodeURIComponent(selected.doc_id)}/file`} download><Download size={15} /> Download verified file</a>
        {!selected.filename && <label>Original file name
          <input value={filename} onChange={(event) => setFilename(event.target.value)} maxLength={255}
            disabled={pending} placeholder="example.txt" />
        </label>}
        <label>Review comment<textarea value={comment} onChange={(event) => setComment(event.target.value)}
          maxLength={1000} rows={3} disabled={pending} /></label>
        <div className="review-actions">
          <button className="upload-submit" value="approve" type="submit" disabled={pending}>{pending ? 'Saving…' : 'Approve document'}</button>
          <button className="outline-button" value="reject" type="submit" disabled={pending}>Reject document</button>
          <button className="outline-button" type="button" disabled={pending} onClick={() => { setSelected(null); setError(''); }}>Cancel</button>
        </div>
      </form>}
    </section>
  );
}
