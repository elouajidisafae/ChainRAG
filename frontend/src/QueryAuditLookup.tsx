import { useState } from 'react';
import type { FormEvent } from 'react';

type QueryEvidence = {
  status: string;
  chunks_sent_to_llm: { label: string; doc_id: string; version: number; chunk_id: string }[];
  cited_sources: { label: string }[];
};

export function QueryAuditLookup({ workspace }: { workspace: string }) {
  const [queryId, setQueryId] = useState('');
  const [record, setRecord] = useState<QueryEvidence>();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function lookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !queryId.trim()) return;
    setPending(true);
    setRecord(undefined);
    setError('');
    try {
      const base = `/api/workspaces/${encodeURIComponent(workspace)}/audit/queries`;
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
        <div><dt>Chunks sent to the model</dt><dd>{record.chunks_sent_to_llm.length}</dd></div>
        <div><dt>Sources cited in the answer</dt><dd>{record.cited_sources.length}</dd></div>
      </dl>
      <details className="audit-proof"><summary>Audit evidence JSON</summary><pre>{JSON.stringify(record, null, 2)}</pre></details>
    </div>}
  </section>;
}
