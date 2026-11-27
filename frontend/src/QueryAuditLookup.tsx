import { useState } from 'react';
import type { FormEvent } from 'react';

type Anchor = {
  status: 'NOT_ANCHORED' | 'VERIFIED' | 'MISMATCH' | 'UNAVAILABLE';
  log_sha256: string;
  anchored_sha256?: string;
  tx_id?: string;
};

const anchorLabels = {
  NOT_ANCHORED: 'Not anchored',
  VERIFIED: 'Matches Fabric anchor',
  MISMATCH: 'Does not match Fabric anchor',
  UNAVAILABLE: 'Fabric anchor unavailable',
};

type QueryEvidence = {
  query_id: string;
  fabric_anchor: Anchor;
  status: string;
  chunks_sent_to_llm: { label: string; doc_id: string; version: number; chunk_id: string }[];
  cited_sources: { label: string }[];
};

export function QueryAuditLookup({ workspace }: { workspace: string }) {
  const [queryId, setQueryId] = useState('');
  const [record, setRecord] = useState<QueryEvidence>();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  const base = `/api/workspaces/${encodeURIComponent(workspace)}/audit/queries`;
  const anchor = record?.fabric_anchor;

  async function anchorLog() {
    if (!record || !anchor || pending) return;
    setPending(true);
    setError('');
    try {
      const response = await fetch(`${base}/${encodeURIComponent(record.query_id)}/anchor`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ expected_sha256: anchor.log_sha256 }),
      });
      if (response.status === 409) throw new Error('The audit log changed. Find the query again before anchoring.');
      if (!response.ok) throw new Error('Fabric did not confirm the query audit anchor.');
      setRecord({ ...record, fabric_anchor: await response.json() });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not anchor the query audit log.');
    } finally {
      setPending(false);
    }
  }

  async function lookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !queryId.trim()) return;
    setPending(true);
    setRecord(undefined);
    setError('');
    try {
      const response = await fetch(`${base}/${encodeURIComponent(queryId.trim())}`);
      if (response.status === 404) throw new Error('No audit record found in this workspace.');
      if (response.status === 422) throw new Error('Enter a valid Query ID.');
      if (!response.ok) throw new Error('Could not read the query audit record.');
      setRecord(await response.json());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not read the query audit record.');
    } finally {
      setPending(false);
    }
  }

  return <section className="upload-card" aria-labelledby="query-audit-heading">
    <h2 id="query-audit-heading">Query audit log</h2>
    <form className="upload-form review-form" onSubmit={lookup}>
      <label>Query ID<input required maxLength={36} value={queryId} disabled={pending}
        onChange={(event) => { setQueryId(event.target.value); setRecord(undefined); setError(''); }} /></label>
      <button className="upload-submit" disabled={pending || !queryId.trim()}>
        {pending ? 'Loading…' : 'Find query'}
      </button>
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {record && <div aria-live="polite">
      <dl className="version-evidence">
        <div><dt>Chunks sent to the model</dt><dd>{Array.isArray(record.chunks_sent_to_llm) ? record.chunks_sent_to_llm.length : 'Unavailable'}</dd></div>
        <div><dt>Sources cited in the answer</dt><dd>{Array.isArray(record.cited_sources) ? record.cited_sources.length : 'Unavailable'}</dd></div>
        {anchor && <>
          <div><dt>Fabric anchor</dt><dd>{anchorLabels[anchor.status]}</dd></div>
          <div><dt>Current log SHA-256</dt><dd><code>{anchor.log_sha256}</code></dd></div>
          {anchor.status === 'MISMATCH' && <div><dt>Anchored SHA-256</dt><dd><code>{anchor.anchored_sha256}</code></dd></div>}
          {anchor.tx_id && <div><dt>Fabric transaction ID</dt><dd><code>{anchor.tx_id}</code></dd></div>}
        </>}
      </dl>
      {anchor?.status === 'NOT_ANCHORED' && <button className="outline-button" disabled={pending} onClick={anchorLog}>
        Anchor query log in Fabric
      </button>}
      <details className="audit-proof"><summary>Audit evidence JSON</summary><pre>{JSON.stringify(record, (key, value) => key === 'fabric_anchor' ? undefined : value, 2)}</pre></details>
    </div>}
  </section>;
}
