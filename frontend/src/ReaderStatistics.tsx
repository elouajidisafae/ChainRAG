import { useEffect, useState } from 'react';
import { WeeklyTrend } from './WorkspaceOverview';
import { reportReasons } from './reportReasons';

type Conversation = { id: string; workspace_id: string; title: string; questions: number; last_question: string };
type Report = { query_id: string; workspace_id: string; conversation_id: string; title: string; reported_at: string;
  reason: string; report_status: string; report_resolution?: { note: string } };
type Stats = {
  totals: { questions: number; conversations: number };
  period_start: string; selected_week: string;
  weeks: { week: string; count: number }[];
  conversations: Conversation[];
  reports: Report[];
};

const format = (date: string) => new Date(date).toLocaleDateString('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });
const group = (status: string) => status === 'RESOLVED' ? 'Resolved' : status === 'CORRECTED' ? 'Corrected' : status === 'OPEN' ? 'Open' : 'In progress';

export function ReaderStatistics({ workspace, onOpenConversation }: {
  workspace: string; onOpenConversation: (workspace: string, conversation: string) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [stats, setStats] = useState<Stats>();
  const [error, setError] = useState(false);
  const [pending, setPending] = useState(true);
  const [reportFilter, setReportFilter] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setPending(true);
    setError(false);
    fetch('/api/activity/reader-statistics?' + new URLSearchParams({ workspace, week: String(offset) }), { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Statistics unavailable');
        return response.json();
      })
      .then(result => { if (!controller.signal.aborted) setStats(result); })
      .catch(() => { if (!controller.signal.aborted) { setStats(undefined); setError(true); } })
      .finally(() => { if (!controller.signal.aborted) setPending(false); });
    return () => controller.abort();
  }, [workspace, offset]);

  const weeks = stats ? Array.from({ length: 8 }, (_, index) => {
    const week = new Date(stats.period_start);
    week.setUTCDate(week.getUTCDate() + index * 7);
    const key = week.toISOString().slice(0, 10);
    return { key, label: 'Week of ' + format(key), count: stats.weeks.find(item => item.week === key)?.count ?? 0 };
  }) : [];
  const reportGroups = ['Open', 'In progress', 'Corrected', 'Resolved'].map(label => ({
    label, count: stats?.reports.filter(report => group(report.report_status) === label).length ?? 0,
  }));
  const selectedReports = stats?.reports.filter(report => !reportFilter || group(report.report_status) === reportFilter) ?? [];
  const selectedCount = weeks.find(week => week.key === stats?.selected_week)?.count ?? 0;

  return <section className="upload-card document-list" aria-label="Personal statistics">
    <h2>Personal statistics</h2>
    {error && <p className="error" role="alert">Could not load personal statistics.</p>}
    {pending && !stats && <p role="status">Loading statistics…</p>}
    {stats && <>
      <div className="demo-metrics">
        <div><span>Saved conversations</span><strong>{stats.totals.conversations}</strong></div>
        <div><span>Saved questions</span><strong>{stats.totals.questions}</strong></div>
        <div><span>Recent reports</span><strong>{stats.reports.length}</strong></div>
      </div>
      <h3>Questions by week</h3>
      <p className="source-meta">Last eight weeks · UTC · Saved questions with a recorded date</p>
      <WeeklyTrend bars={weeks} unit="questions" selected={stats.selected_week}
        select={key => setOffset(7 - weeks.findIndex(week => week.key === key))} />
      <h3 className="manager-period-label">Week of {format(stats.selected_week)}</h3>
      {pending ? <p role="status">Loading this week…</p> : stats.conversations.length ? <>
        <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th>Conversation</th><th>Questions</th><th>Last question (UTC)</th><th>Open</th></tr></thead>
          <tbody>{stats.conversations.map(item => <tr key={item.id}>
            <td>{item.title}</td><td>{item.questions}</td><td>{format(item.last_question)}</td>
            <td><button type="button" className="outline-button" onClick={() => onOpenConversation(item.workspace_id, item.id)}>Open conversation</button></td>
          </tr>)}</tbody>
        </table></div>
        {stats.conversations.reduce((total, row) => total + row.questions, 0) < selectedCount && <p className="source-meta">Showing the 100 most recent conversations this week.</p>}
      </> : <p className="source-meta">No saved questions this week.</p>}
      <h3>My reports</h3>
      <p className="source-meta">Up to 100 most recent reports in the selected workspaces</p>
      {stats.reports.length ? <>
        <div className="manager-report-chart" role="group" aria-label="Filter my reports">
          {reportGroups.map(({ label, count }) => <button type="button" key={label} aria-pressed={reportFilter === label}
            onClick={() => setReportFilter(reportFilter === label ? '' : label)}>
            <span>{label}</span><strong>{count}</strong>
            <span className="manager-report-track" aria-hidden="true"><span className={['Corrected', 'Resolved'].includes(label) ? 'correction-completed' : undefined}
              style={{ width: count / stats.reports.length * 100 + '%' }} /></span>
          </button>)}
        </div>
        {selectedReports.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th>Reported (UTC)</th><th>Conversation</th><th>Reason</th><th>Status</th><th>Manager response</th><th>Open</th></tr></thead>
          <tbody>{selectedReports.map(report => <tr key={report.query_id}>
            <td>{format(report.reported_at)}</td><td>{report.title}</td><td>{reportReasons[report.reason] ?? report.reason}</td>
            <td>{group(report.report_status)}</td><td>{report.report_resolution?.note ?? '—'}</td>
            <td><button type="button" className="outline-button"
              onClick={() => onOpenConversation(report.workspace_id, report.conversation_id)}>Open conversation</button></td>
          </tr>)}</tbody>
        </table></div> : <p className="source-meta">No reports match this status.</p>}
      </> : <p className="source-meta">No reports yet.</p>}
    </>}
  </section>;
}
