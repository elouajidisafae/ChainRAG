import { useEffect, useState } from 'react';
import { Activity } from 'lucide-react';

const actionLabels: Record<string, string> = {
  account_created: 'Account created',
  account_status: 'Account status changed',
  workspace_created: 'Workspace created',
  membership_changed: 'Membership changed',
  document_uploaded: 'Document uploaded',
  document_approved: 'Document approved',
  document_rejected: 'Document rejected',
  document_revoked: 'Document revoked',
  document_audited: 'Document audited',
  document_anchored: 'Document audit anchored',
  receipt_verified: 'Receipt verified',
  query_anchored: 'Query log anchored',
  conversation: 'Conversation updated',
};

type ActivityData = {
  is_admin: boolean;
  workspaces: { workspace_id: string; name: string; role: string }[];
  counts: { action: string; count: number }[];
  entries: {
    workspace_id: string | null;
    action: string;
    target: string;
    result: string;
    tx_id: string | null;
    occurred_at: string;
  }[];
};

const label = (value: string) => actionLabels[value] ?? value.replaceAll('_', ' ');

export function MyActivity({ initialWorkspace }: { initialWorkspace: string }) {
  const [workspace, setWorkspace] = useState(initialWorkspace || 'all');
  const [action, setAction] = useState('all');
  const [data, setData] = useState<ActivityData>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ workspace, action });
    setError('');
    setLoading(true);
    fetch(`/api/activity?${params}`, { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Could not load your activity.');
        return response.json();
      })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(() => { if (!controller.signal.aborted) { setData(undefined); setError('Could not load your activity.'); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [workspace, action]);

  const counts = data?.counts ?? [];
  const total = counts.reduce((sum, item) => sum + item.count, 0);
  const biggest = Math.max(1, ...counts.map(item => item.count));
  const selectedCount = action === 'all' ? total : counts.find(item => item.action === action)?.count ?? 0;

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Activity size={18} /><h1>My Activity</h1></div></header>
    <div className="documents-content activity-dashboard">
      <section className="upload-card activity-filters" aria-label="Activity filters">
        <label>Workspace
          <select className="workspace-select" value={workspace} onChange={event => {
            setWorkspace(event.target.value);
            setAction('all');
          }}>
            <option value="all">All workspaces</option>
            {data?.is_admin && <option value="administration">Administration</option>}
            {data?.workspaces.map(item => <option key={item.workspace_id} value={item.workspace_id}>{item.name}</option>)}
          </select>
        </label>
        <label>Action
          <select className="workspace-select" value={action} onChange={event => setAction(event.target.value)}>
            <option value="all">All actions</option>
            {counts.map(item => <option key={item.action} value={item.action}>{label(item.action)}</option>)}
          </select>
        </label>
      </section>
      {error && <p className="error" role="alert">{error}</p>}
      {loading ? <p role="status">Loading activity…</p> : data && <>
        <div className="activity-overview">
          <section className="upload-card activity-metrics" aria-label="Activity overview">
            <div><span>Recorded activities</span><strong>{total}</strong></div>
            <div><span>Active workspace memberships</span><strong>{data.workspaces.length}</strong></div>
            <div><span>Action types recorded</span><strong>{counts.length}</strong></div>
          </section>
          <section className="upload-card" aria-labelledby="activity-breakdown">
            <h2 id="activity-breakdown">Activity by action</h2>
            {counts.length ? <ul className="activity-bars">
              {[...counts].sort((a, b) => b.count - a.count).map(item => <li key={item.action}>
                <span>{label(item.action)}</span><strong>{item.count}</strong>
                <span aria-hidden="true" className="activity-bar"><span style={{ width: `${item.count / biggest * 100}%` }} /></span>
              </li>)}
            </ul> : <p className="source-meta">No activity recorded in this scope yet.</p>}
          </section>
        </div>
        <section className="upload-card" aria-labelledby="recent-activity">
          <div className="version-heading"><h2 id="recent-activity">Recent activity</h2>
            <span className="source-meta">{data.entries.length} of {selectedCount} shown</span></div>
          {data.entries.length ? <div className="activity-table-wrap"><table className="activity-table">
            <thead><tr><th scope="col">Date</th><th scope="col">Workspace</th><th scope="col">Action</th>
              <th scope="col">Item</th><th scope="col">Recorded result</th><th scope="col">Fabric transaction</th></tr></thead>
            <tbody>{data.entries.map((entry, index) => <tr key={`${entry.occurred_at}-${index}`}>
              <td>{new Date(entry.occurred_at).toLocaleString('en-GB')}</td>
              <td>{entry.workspace_id ? data.workspaces.find(item => item.workspace_id === entry.workspace_id)?.name ?? entry.workspace_id : 'Administration'}</td>
              <td>{label(entry.action)}</td><td>{entry.target}</td>
              <td><span className="activity-result">{label(entry.result)}</span></td>
              <td>{entry.tx_id ? <code>{entry.tx_id}</code> : '—'}</td>
            </tr>)}</tbody>
          </table></div> : <p className="source-meta">No matching activity.</p>}
        </section>
      </>}
    </div>
  </main>;
}
