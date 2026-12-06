import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { AlertTriangle, Flag } from 'lucide-react';
import { CorrectionCase, caseStatusLabels } from './CorrectionCase';
import { reportReasons as reasons } from './reportReasons';

export function ReportAnswer({ workspace, queryId, question, answer, sources, reported, onReported }: {
  workspace: string; queryId: string; question: string; answer: string; sources: { label: string; excerpt: string }[]; reported?: boolean; onReported: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [shareContext, setShareContext] = useState(false);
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
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason, share_context: shareContext }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not submit the report.');
      setOutcome(result.status === 'already_reported' ? 'Already reported' : 'Report sent to the workspace manager.');
      setOpen(false);
      onReported();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not submit the report. Please try again.');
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
      <label className="report-share-option"><input type="checkbox" checked={shareContext} disabled={pending}
        onChange={event => setShareContext(event.target.checked)} /> Share excerpts from this question, answer and cited sources</label>
      {shareContext && <div className="case-note">
        <h4>Preview shared with the workspace manager</h4>
        <p>{Array.from(question).slice(0, 500).join('')}</p>
        <p>{Array.from(answer).slice(0, 1500).join('')}</p>
        {sources.map(source => <p key={source.label}><strong>{source.label}</strong> {Array.from(source.excerpt).slice(0, 350).join('')}</p>)}
      </div>}
      <button className="outline-button" disabled={pending}>{pending ? 'Sending…' : 'Send report'}</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>}
  </div>;
}

export type AnswerReport = {
  query_id: string;
  reason: string;
  reported_at: string;
  correction_case?: { status?: string };
  review_status: 'OPEN' | 'UNDER_REVIEW' | 'RESOLVED';
  review_note: string;
  document_names?: Record<string, string>;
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

type ReportGroup = {
  name: string;
  reports: Map<string, AnswerReport>;
  versions: Map<number | null, Map<string, AnswerReport>>;
};

function groupReports(reports: AnswerReport[]) {
  const groups = new Map<string | null, ReportGroup>();
  for (const report of reports) {
    const sources = report.sources.length ? report.sources : [{ doc_id: null, version: null }];
    for (const { doc_id, version } of sources) {
      const name = doc_id ? report.document_names?.[doc_id] ?? doc_id : 'No source identified';
      const group = groups.get(doc_id) ?? { name, reports: new Map(), versions: new Map() };
      if (doc_id && group.name === doc_id) group.name = name;
      group.reports.set(report.query_id, report);
      const entries = group.versions.get(version) ?? new Map();
      entries.set(report.query_id, report);
      group.versions.set(version, entries);
      groups.set(doc_id, group);
    }
  }
  return [...groups].sort(([, left], [, right]) => right.reports.size - left.reports.size || left.name.localeCompare(right.name));
}

export function unresolved(report: AnswerReport) {
  return report.review_status !== 'RESOLVED'
    && !['CORRECTED', 'RESOLVED'].includes(report.correction_case?.status ?? '');
}

export function AnswerReports({ workspace, userId, documentsRevision, onBusy }: { workspace: string; userId?: string | null; documentsRevision: number; onBusy: (busy: boolean) => void }) {
  const [reports, setReports] = useState<AnswerReport[]>();
  const [alerts, setAlerts] = useState<ReportAlert[]>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<{ queryId: string; source?: { doc_id: string; version: number } }>();
  const [selectedDoc, setSelectedDoc] = useState<string | null>();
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

  const visible = filter ? reports?.filter(report => report.sources.some(item =>
    item.doc_id === filter.doc_id && String(item.version) === filter.version)) : reports;
  const groups = groupReports(visible ?? []).filter(([id]) => !filter || filter.doc_id === id);
  const activeGroup = groups.find(([doc]) => doc === selectedDoc)?.[1];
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
        <button className="outline-button" onClick={() => { setFilter(alert); setSelectedDoc(alert.doc_id); }}>View reports</button>
      </li>)}
    </ul>}
    {filter && <p className="decision-notice">Showing {filter.doc_id} · Version {filter.version}{' '}
      <button className="outline-button" onClick={() => { setFilter(undefined); setSelectedDoc(undefined); }}>Show all reports</button></p>}
    {error ? <p className="error" role="alert">{error}</p> : !visible ? <p role="status">Loading reports…</p>
      : visible.length === 0 ? <p className="source-meta">No matching answer reports.</p>
      : <>
        <p className="source-meta">{visible.length} recent reports. A report may appear under multiple cited documents.</p>
        <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th scope="col">Document</th><th scope="col">Cited versions</th><th scope="col">Unresolved reports</th>
            <th scope="col">Reasons</th><th scope="col">Actions</th></tr></thead>
          <tbody>{groups.map(([id, group]) => {
            const entries = [...group.reports.values()];
            return <tr key={id}><th scope="row">{group.name}
              {id && group.name !== id && <p className="source-meta"><code>{id}</code></p>}</th>
              <td>{[...group.versions.keys()].filter((version): version is number => version !== null && (!filter || String(version) === filter.version)).sort((a, b) => a - b).join(', ') || '—'}</td>
              <td>{entries.filter(unresolved).length} of {entries.length}</td>
              <td>{[...new Set(entries.map(report => reasons[report.reason] ?? report.reason))].join(', ')}</td>
              <td><button className="outline-button" aria-expanded={selectedDoc === id}
                onClick={() => setSelectedDoc(selectedDoc === id ? undefined : id)}>
                {selectedDoc === id ? 'Hide reports' : 'View reports'}</button></td>
            </tr>;
          })}</tbody>
        </table></div>
        {activeGroup && <section className="report-document-group" aria-label={`Reports for ${activeGroup.name}`}>
          <h3>{activeGroup.name}</h3>
          {[...activeGroup.versions].filter(([version]) => !filter || String(version) === filter.version).sort(([left], [right]) => (right ?? 0) - (left ?? 0)).map(([version, entries]) =>
            <div key={version}><h4>{version === null ? 'Reports without a cited version' : `Version ${version}`}</h4>
              <div className="activity-table-wrap"><table className="activity-table workspace-table">
                <thead><tr><th scope="col">Reported</th><th scope="col">Reason</th><th scope="col">Query ID</th>
                  <th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
                <tbody>{[...entries.values()].map(report => <tr key={report.query_id}>
                  <td>{new Date(report.reported_at).toLocaleString('en-GB')}</td><td>{reasons[report.reason] ?? report.reason}</td>
                  <td><code>{report.query_id}</code></td>
                  <td><span className={`table-status table-status-${!unresolved(report) ? 'approved' : 'pending'}`}>
                    {caseStatusLabels[report.correction_case?.status ?? ''] ?? statusLabels[report.review_status]}</span></td>
                  <td><button className="outline-button" onClick={() => setSelected({
                    queryId: report.query_id,
                    source: selectedDoc && version !== null ? { doc_id: selectedDoc, version } : undefined,
                  })}>Open case</button></td>
                </tr>)}</tbody>
              </table></div>
            </div>)}
        </section>}
      </>}
    {selected && <CorrectionCase workspace={workspace} queryId={selected.queryId} preferredSource={selected.source}
      manager userId={userId} onBusy={onBusy} onClose={() => setSelected(undefined)} onChanged={() => setRevision(value => value + 1)} />}
  </section>;
}
