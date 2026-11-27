import { useState } from 'react';
import type { FormEvent } from 'react';

type VerifiedReceipt = {
  doc_id: string;
  version: number;
  issued_at: string;
  attestation_sha256: string;
  tx_id: string;
};

export function AuditReceiptCheck({ workspace, disabled, onBusy }: {
  workspace: string;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
}) {
  const [file, setFile] = useState<File>();
  const [receipt, setReceipt] = useState<VerifiedReceipt>();
  const [error, setError] = useState('');

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || disabled) return;
    setError('');
    setReceipt(undefined);
    if (file.size > 64 * 1024) {
      setError('Choose a JSON audit receipt under 64 KiB.');
      return;
    }
    onBusy(true);
    try {
      const result = await fetch(`/api/workspaces/${encodeURIComponent(workspace)}/audit/verify-receipt`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(JSON.parse(await file.text())),
      });
      if (result.status === 403) throw new Error('An Auditor role is required in this workspace.');
      if (result.status === 404) throw new Error('No matching audit anchor was found in Fabric.');
      if (result.status === 422) throw new Error('The receipt is invalid or belongs to a different workspace or auditor.');
      if (!result.ok) throw new Error('Could not verify the receipt. Check the backend and Fabric gateway.');
      setReceipt(await result.json());
    } catch (failure) {
      setError(failure instanceof SyntaxError ? 'This file is not valid JSON.'
        : failure instanceof Error ? failure.message : 'Could not verify the receipt.');
    } finally {
      onBusy(false);
    }
  }

  return <section className="upload-card" aria-labelledby="audit-receipt">
    <h2 id="audit-receipt">Verify an audit receipt</h2>
    <form className="upload-form review-form" onSubmit={verify}>
      <label>Audit receipt JSON
        <input type="file" accept=".json,application/json" disabled={disabled} onChange={(event) => {
          setFile(event.target.files?.[0]);
          setError('');
          setReceipt(undefined);
        }} />
      </label>
      <button className="upload-submit" disabled={disabled || !file}>Verify receipt</button>
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {receipt && <div aria-live="polite">
      <h3>Signature and Fabric anchor verified</h3>
      <dl className="version-evidence">
        <div><dt>Document</dt><dd>{receipt.doc_id} · Version {receipt.version}</dd></div>
        <div><dt>Audit issued</dt><dd>{new Date(receipt.issued_at).toLocaleString()}</dd></div>
        <div><dt>Attestation SHA-256</dt><dd><code>{receipt.attestation_sha256}</code></dd></div>
        <div><dt>Fabric transaction ID</dt><dd><code>{receipt.tx_id}</code></dd></div>
      </dl>
    </div>}
  </section>;
}
