import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { BarChart3 } from 'lucide-react';
import { unresolved } from './AnswerReports';
import type { AnswerReport } from './AnswerReports';
import { CorrectionCase, caseStatusLabels } from './CorrectionCase';
import { statusLabels } from './DocumentList';
import type { DocumentRecord, DocumentVersion } from './DocumentList';
import { RoleTransactionDialog } from './RoleHistory';
import type { RoleChange } from './RoleHistory';
import { reportReasons } from './reportReasons';

type Bar = { key: string; label: string; count: number };
type ReportGroup = { label: string; docId?: string; version?: number; reports: Map<string, AnswerReport> };

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error('Workspace statistics unavailable');
  return response.json();
}

function Bars({ bars, selected, select }: { bars: Bar[]; selected: string; select: (key: string) => void }) {
  const maximum = Math.max(1, ...bars.map(bar => bar.count));
  return <div className="overview-chart-bars">
    {bars.map(bar => <button key={bar.key} type="button" className="overview-bar" aria-pressed={bar.key === selected} onClick={() => select(bar.key)}>
      <span>{bar.label}</span><strong>{bar.count}</strong>
      <span className="overview-bar-track" aria-hidden="true"><span className="overview-fill-good" style={{ width: 100 * bar.count / maximum + '%' }} /></span>
    </button>)}
  </div>;
}

const date = (stamp: string) => new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(stamp));

function startOfWeek(stamp: string | number) {
  const day = new Date(stamp);
  day.setUTCHours(0, 0, 0, 0);
  day.setUTCDate(day.getUTCDate() - (day.getUTCDay() + 6) % 7);
  return day.toISOString().slice(0, 10);
}

function State({ pending, error, children }: { pending: boolean; error: boolean; children: ReactNode }) {
  return error ? <p className="error" role="alert">Could not load these statistics.</p>
    : pending ? <p role="status">Loading statistics…</p> : children;
}

export function WorkspaceOverview({ workspace, workspaceControl, userId, onBusy, onReview }: {
  workspace: string; workspaceControl: ReactNode; userId?: string | null; onBusy: (busy: boolean) => void; onReview: () => void;
}) {
  const [revision, refresh] = useState(0);
  const [versions, setVersions] = useState<DocumentVersion[] | null>();
  const [reports, setReports] = useState<AnswerReport[] | null>();
  const [roles, setRoles] = useState<RoleChange[] | null>();
  const [versionFilter, setVersionFilter] = useState('PENDING');
  const [groupFilter, setGroupFilter] = useState('');
  const [roleWeek, setRoleWeek] = useState('');
  const [caseSelection, setCaseSelection] = useState<{ queryId: string; source?: { doc_id: string; version: number } }>();
  const [transaction, setTransaction] = useState<RoleChange>();

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const base = '/api/workspaces/' + encodeURIComponent(workspace);
    setVersions(undefined);
    setReports(undefined);
    setRoles(undefined);

    async function loadVersions() {
      const documents = await read<DocumentRecord[]>(base + '/documents', signal);
      const records: DocumentVersion[] = [];
      for (let index = 0; index < documents.length; index += 5) {
        const batch = await Promise.all(documents.slice(index, index + 5).map(async document => {
          const list = await read<DocumentVersion[]>(base + '/documents/' + encodeURIComponent(document.doc_id) + '/versions', signal);
          return list.map(version => ({ ...version, filename: version.filename ?? document.filename }));
        }));
        records.push(...batch.flat());
      }
      return records.sort((left, right) => right.created_at.localeCompare(left.created_at));
    }

    void loadVersions().then(result => { if (!signal.aborted) setVersions(result); })
      .catch(() => { if (!signal.aborted) setVersions(null); });
    void read<AnswerReport[]>(base + '/answer-reports', signal).then(result => { if (!signal.aborted) setReports(result); })
      .catch(() => { if (!signal.aborted) setReports(null); });
    void read<RoleChange[]>(base + '/role-history', signal).then(result => { if (!signal.aborted) setRoles(result); })
      .catch(() => { if (!signal.aborted) setRoles(null); });
    return () => controller.abort();
  }, [workspace, revision]);

  const versionBars = ['PENDING', 'APPROVED', 'REJECTED', 'SUPERSEDED', 'REVOKED'].map(status => ({
    key: status, label: statusLabels[status], count: versions?.filter(version => version.status === status).length ?? 0,
  }));
  const pendingVersions = versions?.filter(version => version.status === 'PENDING') ?? [];
  const oldest = pendingVersions.at(-1);
  const pendingAge = oldest ? Math.max(0, Math.floor((Date.now() - Date.parse(oldest.created_at)) / 86_400_000)) : null;
  const groups = new Map<string, ReportGroup>();
  for (const report of reports ?? []) {
    if (!report.sources?.length) {
      const group = groups.get('none') ?? { label: 'No cited source', reports: new Map() };
      group.reports.set(report.query_id, report);
      groups.set('none', group);
    }
    for (const source of report.sources ?? []) {
      const key = JSON.stringify([source.doc_id, source.version]);
      const group = groups.get(key) ?? { docId: source.doc_id, version: source.version,
        label: (report.document_names?.[source.doc_id] ?? source.doc_id) + ' · Version ' + source.version, reports: new Map() };
      group.reports.set(report.query_id, report);
      groups.set(key, group);
    }
  }
  const groupBars = [...groups].map(([key, group]) => ({ key, label: group.label, count: group.reports.size })).sort((a, b) => b.count - a.count);
  const activeGroup = groups.has(groupFilter) ? groupFilter : groupBars[0]?.key;
  const selectedGroup = groups.get(activeGroup);
  const roleBars = Array.from({ length: 8 }, (_, index) => {
    const key = startOfWeek(Date.now() - (7 - index) * 7 * 86_400_000);
    return { key, label: 'Week of ' + date(key), count: roles?.filter(row => startOfWeek(row.recorded_at) === key).length ?? 0 };
  });
  const activeWeek = roleWeek || roleBars.at(-1)!.key;
  const roleRows = (roles ?? []).filter(row => startOfWeek(row.recorded_at) === activeWeek);

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><BarChart3 size={18} /><h1>Workspace Overview</h1></div>{workspaceControl}</header>
    <div className="documents-content admin-dashboard manager-overview">
      <section className="upload-card document-list" aria-label="Document lifecycle">
        <div className="manager-section-heading"><h2>Document lifecycle</h2><button className="outline-button" onClick={onReview}>Open review queue</button></div>
        <p className="source-meta">All registered versions in this workspace</p>
        <State pending={versions === undefined} error={versions === null}>
          <div className="demo-metrics">
            <div><span>Registered versions</span><strong>{versions?.length}</strong></div>
            <div><span>Pending review</span><strong>{pendingVersions.length}</strong></div>
            <div><span>Oldest pending version</span><strong>{pendingAge === null ? '—' : pendingAge + ' days'}</strong></div>
          </div>
          <Bars bars={versionBars} selected={versionFilter} select={setVersionFilter} />
          <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th>Document</th><th>Version</th><th>Status</th><th>Submitted (UTC)</th></tr></thead>
            <tbody>{versions?.filter(version => version.status === versionFilter).map(version => <tr key={version.doc_id + ':' + version.version}>
              <td>{version.filename ?? version.doc_id}{version.filename && <small>{version.doc_id}</small>}</td>
              <td>{version.version}</td><td>{statusLabels[version.status]}</td><td>{date(version.created_at)}</td>
            </tr>)}</tbody>
          </table></div>
          {!versions?.some(version => version.status === versionFilter) && <p className="source-meta">No versions with this status.</p>}
        </State>
      </section>
      <section className="upload-card document-list" aria-label="Answer reports by document">
        <h2>Answer reports by document</h2>
        <p className="source-meta">Recent reports from the review queue. A report can cite multiple versions.</p>
        <State pending={reports === undefined} error={reports === null}>
          <div className="demo-metrics">
            <div><span>Unique recent reports</span><strong>{reports?.length}</strong></div>
            <div><span>Unresolved</span><strong>{reports?.filter(unresolved).length}</strong></div>
            <div><span>Corrected or resolved</span><strong>{reports?.filter(report => !unresolved(report)).length}</strong></div>
          </div>
          <Bars bars={groupBars} selected={activeGroup ?? ''} select={setGroupFilter} />
          {selectedGroup ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th>Reported (UTC)</th><th>Reason</th><th>Status</th><th>Case</th></tr></thead>
            <tbody>{[...selectedGroup.reports.values()].map(report => <tr key={report.query_id}>
              <td>{date(report.reported_at)}</td><td>{reportReasons[report.reason] ?? report.reason}</td>
              <td>{caseStatusLabels[report.correction_case?.status ?? ''] ?? (unresolved(report) ? 'Open or under review' : 'Resolved')}</td>
              <td><button className="outline-button" onClick={() => setCaseSelection({ queryId: report.query_id,
                source: selectedGroup.docId && selectedGroup.version !== undefined ? { doc_id: selectedGroup.docId, version: selectedGroup.version } : undefined })}>Open case</button></td>
            </tr>)}</tbody>
          </table></div> : <p className="source-meta">No recent reports.</p>}
        </State>
      </section>
      <section className="upload-card document-list" aria-label="Access changes">
        <h2>Access changes</h2>
        <p className="source-meta">Last eight weeks · Weeks start Monday (UTC)</p>
        <State pending={roles === undefined} error={roles === null}>
          <Bars bars={roleBars} selected={activeWeek} select={setRoleWeek} />
          <div className="demo-metrics" aria-label="Selected week totals">
            <div><span>Roles assigned</span><strong>{roleRows.filter(row => !row.previous_role && row.new_role).length}</strong></div>
            <div><span>Roles changed</span><strong>{roleRows.filter(row => row.previous_role && row.new_role).length}</strong></div>
            <div><span>Roles removed</span><strong>{roleRows.filter(row => row.previous_role && !row.new_role).length}</strong></div>
          </div>
          {roleRows.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th>Date (UTC)</th><th>Account</th><th>Previous role</th><th>New role</th><th>Fabric evidence</th></tr></thead>
            <tbody>{roleRows.map(row => <tr key={row.tx_id + ':' + row.user_id}>
              <td>{date(row.recorded_at)}</td><td>{row.user_id}</td><td>{row.previous_role || 'None'}</td><td>{row.new_role || 'Removed'}</td>
              <td><button className="outline-button" onClick={() => setTransaction(row)}>Transaction details</button></td>
            </tr>)}</tbody>
          </table></div> : <p className="source-meta">No access changes recorded for this week.</p>}
        </State>
      </section>
    </div>
    {transaction && <RoleTransactionDialog selected={transaction} onClose={() => setTransaction(undefined)} />}
    {caseSelection && <CorrectionCase workspace={workspace} queryId={caseSelection.queryId} manager userId={userId} preferredSource={caseSelection.source}
      onBusy={onBusy} onClose={() => setCaseSelection(undefined)} onChanged={() => refresh(value => value + 1)} />}
  </main>;
}
