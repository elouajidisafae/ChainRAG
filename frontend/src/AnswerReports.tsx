import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { AlertTriangle, Flag } from 'lucide-react';
import { CorrectionCase, caseStatusLabels } from './CorrectionCase';

const reasons: Record<string, string> = {
  incorrect_answer: 'Incorrect answer',
  irrelevant_source: 'Irrelevant source',
  outdated_information: 'Outdated information',
  other: 'Other concern',
};

export function ReportAnswer({ workspace, queryId, reported, onReported }: {
  workspace: string; queryId: string; reported?: boolean; onReported: () => void;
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
      onReported();
    } catch {
      setError('Could not submit the report. Please try again.');
    } finally {
      setPending(false);
    }
  }

  return <div className="answer-report">
    {reported || outcome ? <p role="status">{outcome || 'Already reported'}</p>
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
  correction_case?: { status?: string };
  review_status: 'OPEN' | 'UNDER_REVIEW' | 'RESOLVED';
  review_note: string;
  sources: { label: string; doc_id: string; version: number; chunk_id: string }[];
};

type ReportAlert = {
  doc_id: string;
  version: string;
  report_count: number;
  unresolved_count: number;
  escalated: boolean;
};

const statusLabels = { OPEN: 'Open', UNDER_REVIEW: 'Under review', RESOLVED: 'Resolved' };

export function AnswerReports({ workspace, userId, documentsRevision, onBusy }: { workspace: string; userId?: string | null; documentsRevision: number; onBusy: (busy: boolean) => void }) {
  const [reports, setReports] = useState<AnswerReport[]>();
  const [alerts, setAlerts] = useState<ReportAlert[]>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<AnswerReport>();
  const [filter, setFilter] = useState<ReportAlert>();
  const [revision, setRevision] = useState(0);
  const base = `/api/workspaces/${encodeURIComponent(workspace)}`;
  const reportPath = filter ? `answer-reports?${new URLSearchParams({ doc_id: filter.doc_id, version: filter.version })}`
    : 'answer-reports';

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [items, groups] = await Promise.all([reportPath, 'report-alerts'].map(async path => {
          const response = await fetch(`${base}/${path}`, { signal: controller.signal });
          if (!response.ok) throw new Error('Could not load answer reports and alerts.');
          return response.json();
        }));
        if (!controller.signal.aborted) { setReports(items); setAlerts(groups); setError(''); }
      } catch {
        if (!controller.signal.aborted) setError('Could not load answer reports and alerts.');
      }
    }
    void load();
    const timer = window.setInterval(load, 60_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [base, reportPath, revision, documentsRevision]);

  const visible = filter ? reports?.filter(report => report.sources.some(source =>
    source.doc_id === filter.doc_id && String(source.version) === filter.version)) : reports;
  return <section className="upload-card" aria-labelledby="answer-reports">
    <div className="version-heading"><h2 id="answer-reports">Answer reports</h2>
      {alerts && alerts.length > 0 && <span className="table-status table-status-pending" role="status">{alerts.length} active alerts</span>}
    </div>
    {alerts && alerts.length > 0 && <ul className="report-alert-list" aria-label="Workspace report alerts">
      {alerts.map(alert => <li key={`${alert.doc_id}/${alert.version}`}>
        <AlertTriangle size={18} aria-hidden="true" />
        <div><strong>{alert.doc_id} · Version {alert.version}</strong>
          <p>{alert.report_count} reports in 7 days · {alert.unresolved_count} unresolved
            {alert.escalated && ' · Escalated to system administration'}</p></div>
        <button className="outline-button" onClick={() => setFilter(alert)}>View reports</button>
      </li>)}
    </ul>}
    {filter && <p className="decision-notice">Showing {filter.doc_id} · Version {filter.version}{' '}
      <button className="outline-button" onClick={() => setFilter(undefined)}>Show all reports</button></p>}
    {error ? <p className="error" role="alert">{error}</p> : !visible ? <p role="status">Loading reports…</p>
      : visible.length === 0 ? <p className="source-meta">No matching answer reports.</p>
      : <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr><th scope="col">Reported</th><th scope="col">Reason</th><th scope="col">Query ID</th>
          <th scope="col">Cited versions</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
        <tbody>{visible.map(report => <tr key={report.query_id}>
          <td>{new Date(report.reported_at).toLocaleString('en-GB')}</td>
          <td>{reasons[report.reason]}</td><td><code>{report.query_id}</code></td>
          <td>{report.sources.map(source => <div key={source.label}>{source.label} · <code>{source.doc_id}</code> · Version {source.version}</div>)}</td>
          <td><span className={`table-status table-status-${report.review_status === 'RESOLVED' || report.correction_case?.status === 'CORRECTED' ? 'approved' : 'pending'}`}>
            {caseStatusLabels[report.correction_case?.status ?? ''] ?? statusLabels[report.review_status]}</span></td>
          <td><button className="outline-button" onClick={() => {
            setSelected(report);
          }}>Open case</button></td>
        </tr>)}</tbody>
      </table></div>}
    {selected && <CorrectionCase workspace={workspace} queryId={selected.query_id} manager userId={userId} onBusy={onBusy}
      onClose={() => setSelected(undefined)} onChanged={() => setRevision(value => value + 1)} />}
  </section>;
}
