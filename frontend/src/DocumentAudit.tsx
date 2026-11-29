import { useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck } from 'lucide-react';
import { CorrectionAudit } from './CorrectionAudit';
import { QueryAuditLookup } from './QueryAuditLookup';
import { AuditReceiptCheck } from './AuditReceiptCheck';

type Attestation = {
  result: 'COMPLIANT' | 'NON_COMPLIANT' | 'NOT_VERIFIED';
  doc_id: string;
  version: number;
  document_status: string;
  issued_at: string;
  fabric_state_sha256: string;
  registered_sha256: string;
  computed_sha256: string;
  registered_merkle_root: string | null;
  computed_merkle_root: string | null;
  computed_chunk_count: number | null;
  file_matches: boolean;
  merkle_matches: boolean | null;
  qdrant?: {
    status: 'MATCH' | 'MISMATCH' | 'NOT_INDEXED' | 'UNAVAILABLE' | 'NO_MANIFEST';
    observed_chunks: number | null;
    invalid_chunks: number | null;
  };
};

type AuditEnvelope = { attestation: Attestation; signature: string };

const indexLabels = {
  MATCH: 'Indexed chunks match the registry',
  MISMATCH: 'Indexed chunks differ from the registry',
  NOT_INDEXED: 'No chunks found for this version',
  UNAVAILABLE: 'Index unavailable',
  NO_MANIFEST: 'No Merkle manifest available',
};

function auditError(status: number) {
  if (status === 403) return 'This workspace requires an Auditor role.';
  if (status === 404) return 'The document version was not found in this workspace.';
  if (status === 422) return 'Check the document ID, version, and original file name.';
  if (status === 503) return 'The independent verifier has not been configured.';
  return 'The verifier could not return a valid attestation. Check the verifier and Fabric gateway.';
}

export function DocumentAudit({ workspace, onBusy, embedded = false }: { workspace: string; onBusy: (busy: boolean) => void; embedded?: boolean }) {
  const [docId, setDocId] = useState('');
  const [version, setVersion] = useState('1');
  const [filename, setFilename] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [envelope, setEnvelope] = useState<AuditEnvelope | null>(null);
  const [anchor, setAnchor] = useState<{ attestation_sha256: string; tx_id: string } | null>(null);
  const [anchorError, setAnchorError] = useState('');
  const result = envelope?.attestation;

  function downloadReceipt() {
    if (!envelope || !anchor) return;
    const file = new Blob([JSON.stringify({ ...envelope, anchor }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(file);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit-${anchor.attestation_sha256}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function anchorAttestation() {
    if (!envelope || pending) return;
    setPending(true);
    onBusy(true);
    setAnchorError('');
    try {
      const { doc_id, version } = envelope.attestation;
      const base = `/api/workspaces/${encodeURIComponent(workspace)}/audit/documents`;
      const response = await fetch(`${base}/${encodeURIComponent(doc_id)}/versions/${version}/anchor`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(envelope),
      });
      if (response.status === 422) throw new Error('Run a fresh audit before anchoring the attestation.');
      if (!response.ok) throw new Error('Fabric did not confirm the audit anchor.');
      setAnchor(await response.json());
    } catch (failure) {
      setAnchorError(failure instanceof Error ? failure.message : 'Unable to anchor the attestation.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  async function audit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !docId.trim()) return;
    const nonce = Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) => byte.toString(16).padStart(2, '0')).join('');
    setPending(true);
    onBusy(true);
    setError('');
    setEnvelope(null);
    setAnchor(null);
    setAnchorError('');
    try {
      const base = `/api/workspaces/${encodeURIComponent(workspace)}/audit/documents`;
      const response = await fetch(`${base}/${encodeURIComponent(docId.trim())}/versions/${encodeURIComponent(version)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nonce, filename: filename.trim() || null }),
      });
      if (!response.ok) throw new Error(auditError(response.status));
      setEnvelope(await response.json());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to run the audit.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const content = <div className={embedded ? "audit-evidence-tools" : "documents-content"}>
      <section className="upload-card" aria-labelledby="audit-document">
        <h2 id="audit-document">Verify a document version</h2>
        <form className="upload-form review-form" onSubmit={audit}>
          <label>Document ID<input required maxLength={128} value={docId} disabled={pending} onChange={(event) => setDocId(event.target.value)} /></label>
          <label>Version<input type="number" required min={1} max={9007199254740991} step={1} value={version} disabled={pending}
            onChange={(event) => setVersion(event.target.value)} /></label>
          <label>Original file name (older uploads only)<input maxLength={255} value={filename} disabled={pending}
            onChange={(event) => setFilename(event.target.value)} /></label>
          <button className="upload-submit" disabled={pending || !docId.trim() || !version}>{pending ? 'Verifying…' : 'Run integrity audit'}</button>
        </form>
        {error && <p className="error" role="alert">{error}</p>}
      </section>
      {result && <section className="upload-card" aria-labelledby="audit-result">
        <div className="version-heading"><h2 id="audit-result">Signed integrity attestation</h2>
          <span className={`service-status ${result.result === 'COMPLIANT' ? 'service-operational' : 'service-not_ready'}`}>
            {result.result === 'COMPLIANT' ? 'Compliant' : result.result === 'NON_COMPLIANT' ? 'Non-compliant' : 'Not verified'}
          </span></div>
        <dl className="version-evidence">
          <div><dt>Document</dt><dd>{result.doc_id} · Version {result.version}</dd></div>
          <div><dt>Registry status</dt><dd>{result.document_status}</dd></div>
          <div><dt>File SHA-256</dt><dd>{result.file_matches ? 'Matches the registry' : 'Does not match the registry'}</dd></div>
          <div><dt>Merkle root</dt><dd>{result.merkle_matches === null ? 'Not checked' : result.merkle_matches ? 'Matches the registry' : 'Does not match the registry'}</dd></div>
          {result.qdrant && <>
            <div><dt>Qdrant chunk integrity</dt><dd>{indexLabels[result.qdrant.status]}</dd></div>
            {result.qdrant.observed_chunks !== null && <div><dt>Qdrant counts</dt><dd>
              {result.qdrant.observed_chunks} observed · {result.qdrant.invalid_chunks} invalid
            </dd></div>}
          </>}
          <div><dt>Fabric record fingerprint</dt><dd><code>{result.fabric_state_sha256}</code></dd></div>
          <div><dt>Signature</dt><dd>Ed25519 signature verified by the backend</dd></div>
        </dl>
        {anchor ? <>
        <dl className="version-evidence" aria-label="Fabric audit receipt">
          <div><dt>Attestation SHA-256</dt><dd><code>{anchor.attestation_sha256}</code></dd></div>
          <div><dt>Fabric transaction ID</dt><dd><code>{anchor.tx_id}</code></dd></div>
        </dl>
        <button className="outline-button" onClick={downloadReceipt}>Download audit receipt</button>
        </> : <button className="upload-submit" disabled={pending} onClick={anchorAttestation}>Anchor in Fabric</button>}
        {anchorError && <p className="error" role="alert">{anchorError}</p>}
        <details className="audit-proof"><summary>Signed JSON</summary><pre>{JSON.stringify(envelope, null, 2)}</pre></details>
      </section>}
      <QueryAuditLookup workspace={workspace} />
      <CorrectionAudit workspace={workspace} />
      <AuditReceiptCheck workspace={workspace} disabled={pending} onBusy={(busy) => {
        setPending(busy);
        onBusy(busy);
      }} />
    </div>;
  if (embedded) return content;
  return <main className="main">
    <header className="topbar"><div className="topbar-title"><ShieldCheck size={18} /><h1>Document audit</h1></div></header>
    {content}
  </main>;
}
