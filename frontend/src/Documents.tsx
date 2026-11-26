import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { FileText, LoaderCircle, Upload } from 'lucide-react';

type Deposit = {
  doc_id: string;
  filename: string;
  version: number;
  scan_verdict: string;
  status: string;
};

const maxBytes = 10 * 1024 * 1024;
const verdictLabels: Record<string, string> = {
  CLEAN: 'Clean',
  SUSPICIOUS: 'Suspicious',
  CRITICAL: 'Critical',
};

function uploadError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'You do not have permission to upload to this workspace.';
  if (status === 409) return 'This document needs an approved version and can have only one pending upload.';
  if (status === 413) return 'The file exceeds the 10 MiB limit.';
  if (status === 422) return 'The file could not be read. Check its format and make sure it contains extractable text.';
  if (status === 502 || status === 503) return 'The document could not be registered. Check that the backend, Fabric gateway, and IPFS are running.';
  return 'The upload failed. Try again.';
}

export function Documents({ workspace, workspaceName, documentId, onUploading, onUploaded }: {
  workspace: string;
  workspaceName: string;
  documentId?: string;
  onUploading: (pending: boolean) => void;
  onUploaded: () => void;
}) {
  const inputId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [deposit, setDeposit] = useState<Deposit | null>(null);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || pending) return;
    const form = event.currentTarget;
    setError('');
    setDeposit(null);
    if (!/\.(pdf|docx|txt|md)$/i.test(file.name) || file.size === 0) {
      setError('Choose a nonempty PDF, DOCX, TXT, or Markdown file.');
      return;
    }
    if (file.size > maxBytes) {
      setError('The file exceeds the 10 MiB limit.');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    setPending(true);
    onUploading(true);
    try {
      const base = `/api/workspaces/${encodeURIComponent(workspace)}/documents`;
      const endpoint = documentId ? `${base}/${encodeURIComponent(documentId)}/versions` : base;
      const response = await fetch(endpoint, { method: 'POST', body });
      if (!response.ok) {
        setError(uploadError(response.status));
        return;
      }
      const result: Deposit = await response.json();
      if (result.status !== 'PENDING' || typeof result.doc_id !== 'string' ||
          typeof result.filename !== 'string' || typeof result.version !== 'number' || typeof result.scan_verdict !== 'string') {
        setError('The backend did not confirm the document status.');
        return;
      }
      setDeposit(result);
      onUploaded();
      setFile(null);
      form.reset();
    } catch {
      setError('Could not complete the upload. Check that ChainRAG is running.');
    } finally {
      setPending(false);
      onUploading(false);
    }
  }

  return (
    <section className="document-upload" aria-labelledby={`${inputId}-heading`}>
      <div className="upload-card">
        <div className="upload-heading">
          <span className="source-icon"><Upload size={19} /></span>
          <div><h2 id={`${inputId}-heading`}>{documentId ? 'Upload a new version' : 'Upload a document'}</h2><p>{workspaceName}</p></div>
        </div>
        <form className="upload-form" onSubmit={upload}>
          <div className="file-control">
            <label htmlFor={inputId}>Choose document file</label>
            <input id={inputId} className="sr-only" type="file" accept=".pdf,.docx,.txt,.md" aria-describedby={`${inputId}-hint`}
              disabled={pending} onChange={(event) => { setFile(event.target.files?.[0] ?? null); setError(''); }} />
            <span>{file?.name ?? 'No file selected'}</span>
          </div>
          <p id={`${inputId}-hint`}>PDF, DOCX, TXT, or Markdown. Maximum size: 10 MiB.</p>
          {error && <p role="alert" className="error">{error}</p>}
          <button className="upload-submit" type="submit" disabled={!file || pending}>
            {pending ? <><LoaderCircle size={17} /> Verifying and uploading…</> : <><Upload size={17} /> {documentId ? 'Upload version' : 'Upload document'}</>}
          </button>
        </form>
      </div>
      {deposit && (
        <article className="upload-card upload-receipt" role="status">
          <div className="upload-heading">
            <span className="source-icon"><FileText size={19} /></span>
            <div><h2>{deposit.filename}</h2><p>Document registered in Fabric</p></div>
          </div>
          <dl>
            <div><dt>Status</dt><dd><span className="pending-badge">Pending review</span></dd></div>
            <div><dt>Version</dt><dd>{deposit.version}</dd></div>
            <div><dt>Scan verdict</dt><dd>{verdictLabels[deposit.scan_verdict.toUpperCase()] ?? 'Unavailable'}</dd></div>
            <div><dt>Document ID</dt><dd><code>{deposit.doc_id}</code></dd></div>
          </dl>
        </article>
      )}
    </section>
  );
}
