import { useState } from 'react';
import type { FormEvent } from 'react';

type EventResult = { event_id: string; action: string; status: string; tx_id: string | null };

export function CorrectionAudit({ workspace }: { workspace: string }) {
  const [query, setQuery] = useState('');
  const [events, setEvents] = useState<EventResult[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !query.trim()) return;
    setError('');
    setEvents(undefined);
    setBusy(true);
    try {
      const url = `/api/workspaces/${encodeURIComponent(workspace)}/answer-reports/${encodeURIComponent(query.trim())}/verify`;
      const response = await fetch(url);
      if (!response.ok) throw new Error(response.status === 404 ? 'No correction case found.' : 'Could not verify case evidence.');
      setEvents((await response.json()).events);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not verify case evidence.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="upload-card" aria-labelledby="correction-audit">
    <h2 id="correction-audit">Verify correction case</h2>
    <form className="upload-form review-form" onSubmit={verify}>
      <label>Reported Query ID<input value={query} maxLength={36} required disabled={busy}
        onChange={event => { setQuery(event.target.value); setEvents(undefined); setError(''); }} /></label>
      <button className="upload-submit" disabled={busy || !query.trim()}>{busy ? 'Verifying…' : 'Verify case evidence'}</button>
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {events && (events.length ? <ul className="document-rows">{events.map(event => <li className="document-row" key={event.event_id}>
      <strong>{event.action.toLowerCase().replaceAll('_', ' ')}</strong>
      <span className={`table-status table-status-${event.status === 'VERIFIED' ? 'approved' : 'pending'}`}>{event.status}</span>
      {event.tx_id && <code>{event.tx_id}</code>}
    </li>)}</ul> : <p className="source-meta">No case events recorded yet.</p>)}
  </section>;
}
