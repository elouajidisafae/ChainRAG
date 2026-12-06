import { useEffect, useState } from 'react';
import { BarChart3 } from 'lucide-react';

const actions = {
  account_created: 'Account created',
  account_status: 'Account status changed',
  workspace_created: 'Workspace created',
  workspace_access_changed: 'Role or audit access changed',
} as const;

type Action = keyof typeof actions;
type Summary = {
  period_start: string;
  selected_week: string;
  as_of: string;
  buckets: { week: string; action: Action; count: number }[];
  entries: { action: Action; target: string; result: string; tx_id: string | null; occurred_at: string }[];
};

const formatWeek = (date: string) => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(date));

export function AdminActivityChart({ revision }: { revision: number }) {
  const [period, setPeriod] = useState(8);
  const [offset, setOffset] = useState(0);
  const [action, setAction] = useState<Action | 'all'>('all');
  const [summary, setSummary] = useState<Summary>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError(false);
    fetch('/api/admin/activity-summary?' + new URLSearchParams({
      weeks: String(period), week: String(offset), action,
    }), { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Activity summary unavailable');
        return response.json();
      })
      .then(result => { if (!controller.signal.aborted) setSummary(result); })
      .catch(() => { if (!controller.signal.aborted) { setSummary(undefined); setError(true); } })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [period, offset, action, revision]);

  const weeks = summary ? Array.from({ length: period }, (_, index) => {
    const start = new Date(summary.period_start);
    start.setUTCDate(start.getUTCDate() + index * 7);
    const date = start.toISOString().slice(0, 10);
    const count = summary.buckets.filter(bucket => bucket.week === date).reduce((total, bucket) => total + bucket.count, 0);
    return { date, count };
  }) : [];
  const max = Math.max(...weeks.map(item => item.count), 1);
  const total = weeks.reduce((sum, item) => sum + item.count, 0);
  const selected = weeks.find(item => item.date === summary?.selected_week);

  return <section className="upload-card document-list admin-action-chart" aria-label="Administrative activity">
    <h2><BarChart3 size={19} /> Administrative activity</h2>
    <div className="admin-chart-controls">
      <div><label htmlFor="admin-activity-period">Period</label><select id="admin-activity-period" className="workspace-select" value={period} disabled={busy} onChange={event => {
        setPeriod(Number(event.target.value)); setOffset(0);
      }}>
        {[4, 8, 12].map(value => <option key={value} value={value}>Last {value} weeks</option>)}
      </select></div>
      <div><label htmlFor="admin-activity-action">Action</label><select id="admin-activity-action" className="workspace-select" value={action} disabled={busy} onChange={event => {
        setAction(event.target.value as Action | 'all'); setOffset(0);
      }}>
        <option value="all">All actions</option>
        {Object.entries(actions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></div>
    </div>
    <p className="source-meta">Your administrative actions · Weeks start Monday (UTC)</p>
    {error && <p className="error" role="alert">Could not load administrative statistics.</p>}
    {busy && !summary && <p role="status">Loading statistics…</p>}
    {summary && <>
      <p><strong>{total}</strong> actions in period</p>
      <div className="admin-week-scroll">
        <div className="admin-week-chart" role="group" aria-label="Select a week" aria-busy={busy}>
          {weeks.map(({ date, count }, index) => <button type="button" key={date} disabled={busy}
            aria-pressed={date === summary.selected_week} aria-label={formatWeek(date) + ', ' + count + ' actions'}
            onClick={() => setOffset(weeks.length - index - 1)}>
            <span className="admin-week-track"><span style={{ height: count ? 100 * count / max + '%' : '2px' }}><strong>{count}</strong></span></span>
            <time dateTime={date}>{formatWeek(date)}</time>
          </button>)}
        </div>
      </div>
      <h3>Week of {formatWeek(summary.selected_week)}</h3>
      {summary.entries.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr><th>Date (UTC)</th><th>Action</th><th>Item</th><th>Result</th><th>Fabric transaction</th></tr></thead>
        <tbody>{summary.entries.map((entry, index) => <tr key={entry.occurred_at + '-' + index}>
          <td>{new Date(entry.occurred_at).toLocaleString('en-GB', { timeZone: 'UTC' })}</td>
          <td>{actions[entry.action]}</td><td>{entry.target}</td><td>{entry.result}</td>
          <td>{entry.tx_id ? <code>{entry.tx_id}</code> : '—'}</td>
        </tr>)}</tbody>
      </table></div> : <p>No matching actions this week.</p>}
      {selected && selected.count > summary.entries.length && <p className="source-meta">Showing the {summary.entries.length} most recent actions this week.</p>}
    </>}
  </section>;
}
