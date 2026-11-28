import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Flag } from 'lucide-react';

const reasons: Record<string, string> = {
  incorrect_answer: 'Incorrect answer',
  irrelevant_source: 'Irrelevant source',
  outdated_information: 'Outdated information',
  other: 'Other concern',
};

export function ReportAnswer({ workspace, queryId, reported }: {
  workspace: string; queryId: string; reported?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('incorrect_answer');
  const [pending, setPending] = useState(false);
  const [outcome, setOutcome] = useState('');
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setError('');
    try {
      const base = `/api/workspaces/${encodeURIComponent(workspace)}/chat/queries`;
      const response = await fetch(`${base}/${encodeURIComponent(queryId)}/report`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }),
      });
      if (!response.ok) throw new Error('Could not submit the report.');
      const result = await response.json();
      setOutcome(result.status === 'already_reported' ? 'Already reported' : 'Report sent to the workspace manager.');
      setOpen(false);
    } catch {
      setError('Could not submit the report. Please try again.');
    } finally {
      setPending(false);
    }
  }

  return <div className="answer-report">
    {reported || outcome ? <p role="status">{reported ? 'Already reported' : outcome}</p>
      : <button className="outline-button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Flag size={13} /> Report an answer
      </button>}
    {!reported && !outcome && open && <form className="answer-report-form" onSubmit={submit}>
      <label>Reason<select className="workspace-select" value={reason} disabled={pending} onChange={event => setReason(event.target.value)}>
        {Object.entries(reasons).map(([value, title]) => <option key={value} value={value}>{title}</option>)}
      </select></label>
      <p className="source-meta">Shares the Query ID and cited source references with the workspace manager.</p>
      <button className="outline-button" disabled={pending}>{pending ? 'Sending…' : 'Send report'}</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>}
  </div>;
}

type AnswerReport = {
  query_id: string;
  reason: string;
  reported_at: string;
  sources: { label: string; doc_id: string; version: number; chunk_id: string }[];
};

export function AnswerReports({ workspace }: { workspace: string }) {
  const [reports, setReports] = useState<AnswerReport[]>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/workspaces/${encodeURIComponent(workspace)}/answer-reports`, {signal: controller.signal})
      .then(response => {
        if (!response.ok) throw new Error('Could not load answer reports.');
        return response.json();
      })
      .then(items => { if (!controller.signal.aborted) setReports(items); })
      .catch(() => { if (!controller.signal.aborted) setError('Could not load answer reports.'); });
    return () => controller.abort();
  }, [workspace]);

  return <section className="upload-card" aria-labelledby="answer-reports">
    <h2 id="answer-reports">Answer reports</h2>
    {error ? <p className="error" role="alert">{error}</p> : !reports ? <p role="status">Loading reports…</p>
      : reports.length === 0 ? <p className="source-meta">No answers have been reported.</p>
      : <div className="activity-table-wrap"><table className="activity-table">
        <thead><tr><th scope="col">Reported</th><th scope="col">Reason</th><th scope="col">Query ID</th><th scope="col">Cited versions</th></tr></thead>
        <tbody>{reports.map(report => <tr key={report.query_id}>
          <td>{new Date(report.reported_at).toLocaleString('en-GB')}</td>
          <td>{reasons[report.reason]}</td><td><code>{report.query_id}</code></td>
          <td>{report.sources.map(source => <div key={source.label}>{source.label} · <code>{source.doc_id}</code> · Version {source.version}</div>)}</td>
        </tr>)}</tbody>
      </table></div>}
  </section>;
}
