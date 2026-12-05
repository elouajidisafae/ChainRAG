import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';

type Anchor = {
  status: 'NOT_ANCHORED' | 'PENDING' | 'VERIFIED' | 'MISMATCH' | 'UNAVAILABLE';
  log_sha256: string;
  anchored_sha256?: string;
  tx_id?: string;
  anchored_by?: string;
};

const anchorLabels = {
  NOT_ANCHORED: 'Not anchored',
  PENDING: 'Anchor pending',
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

  const activeId = record?.query_id;
  const anchorStatus = anchor?.status;
  useEffect(() => {
    if (!activeId || (anchorStatus !== 'PENDING' && anchorStatus !== 'UNAVAILABLE')) return;
    const controller = new AbortController();
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`${base}/${encodeURIComponent(activeId)}`, { signal: controller.signal });
        if (response.ok && !controller.signal.aborted) setRecord(await response.json());
      } catch {
        // Keep the last observed status until the next check.
      }
    }, 5000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [activeId, anchorStatus, base]);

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
          {anchor.anchored_by && <div><dt>Anchored by</dt><dd>{anchor.anchored_by}</dd></div>}
          {anchor.tx_id && <div><dt>Fabric transaction ID</dt><dd><code>{anchor.tx_id}</code></dd></div>}
        </>}
      </dl>
      <details className="audit-proof"><summary>Audit evidence JSON</summary><pre>{JSON.stringify(record, (key, value) => key === 'fabric_anchor' ? undefined : value, 2)}</pre></details>
    </div>}
  </section>;
}
