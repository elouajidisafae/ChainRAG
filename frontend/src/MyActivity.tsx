import { useEffect, useState } from 'react';
import { ReaderStatistics } from './ReaderStatistics';
import { Activity, ArrowUpRight, Layers3, MessageSquare, Clock } from 'lucide-react';

const actionLabels: Record<string, string> = {
  account_created: 'Account created',
  account_status: 'Account status changed',
  workspace_created: 'Workspace created',
  membership_changed: 'Membership changed',
  document_uploaded: 'Document uploaded',
  document_approved: 'Document approved',
  document_rejected: 'Document rejected',
  document_revoked: 'Document revoked',
  audit_report_created: 'Audit report created',
  document_audited: 'Document audited',
  document_anchored: 'Document audit anchored',
  receipt_verified: 'Receipt verified',
  query_anchored: 'Query log anchored',
  conversation: 'Conversation updated',
  answer_reported: 'Answer reported',
  report_reviewed: 'Report reviewed',
  workspace_access_changed: 'Workspace access changed',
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
    conversation_id?: string | null;
  }[];
};

const label = (value: string) => actionLabels[value] ?? value.replaceAll('_', ' ');

export function MyActivity({ admin, initialWorkspace, onOpenConversation }: {
  admin: boolean;
  initialWorkspace: string;
  onOpenConversation: (workspace: string, conversation: string) => void;
}) {
  const [workspace, setWorkspace] = useState(initialWorkspace || 'all');
  const [action, setAction] = useState('all');
  const [data, setData] = useState<ActivityData>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ action });
    if (!admin) params.set('workspace', workspace);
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
  }, [admin, workspace, action]);

  const counts = data?.counts ?? [];
  const total = counts.reduce((sum, item) => sum + item.count, 0);
  const readerWorkspace = !admin && data?.workspaces.some(item => item.role === 'End User' && (workspace === 'all' || item.workspace_id === workspace));
  const conversationView = readerWorkspace &&
    (action === 'conversation' || (action === 'all' && counts.every(item => item.action === 'conversation')));
  const biggest = Math.max(1, ...counts.map(item => item.count));
  const showTransactions = Boolean(data?.entries.some(entry => entry.tx_id));
  const selectedCount = action === 'all' ? total : counts.find(item => item.action === action)?.count ?? 0;

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Activity size={18} /><h1>{admin ? 'Activity' : 'My Activity'}</h1></div></header>
    <div className="documents-content activity-dashboard">
      <section className={`upload-card activity-filters ${admin ? "activity-filters-admin" : ""}`} aria-label="Activity filters">
        {!admin && (data && data.workspaces.length === 1
          ? <div className="activity-workspace"><span>Workspace</span>
            <div className="workspace-current"><Layers3 size={16} /><strong>{data.workspaces[0].name}</strong></div>
          </div>
          : <label>Workspace
          <select className="workspace-select" value={workspace} onChange={event => {
            setWorkspace(event.target.value);
            setAction('all');
          }}>
            <option value="all">All workspaces</option>
            {data?.workspaces.map(item => <option key={item.workspace_id} value={item.workspace_id}>{item.name}</option>)}
          </select>
        </label>)}
        <label>Action
          <select className="workspace-select" value={action} onChange={event => setAction(event.target.value)}>
            <option value="all">All actions</option>
            {counts.map(item => <option key={item.action} value={item.action}>{label(item.action)}</option>)}
          </select>
        </label>
      </section>
      {readerWorkspace && <ReaderStatistics key={workspace} workspace={workspace} onOpenConversation={onOpenConversation} />}
      {error && <p className="error" role="alert">{error}</p>}
      {loading ? <p role="status">Loading activity…</p> : data && <>
        <section className="activity-cards" aria-label="Activity overview">
          <div className="upload-card activity-metric"><MessageSquare size={19} /><span>Conversations</span>
            <strong>{counts.find(item => item.action === 'conversation')?.count ?? 0}</strong></div>
          {!admin && <div className="upload-card activity-metric"><Layers3 size={19} /><span>Accessible workspaces</span>
            <strong>{data.workspaces.length}</strong></div>}
          <div className="upload-card activity-metric"><Clock size={19} /><span>Recorded activities</span><strong>{total}</strong></div>
        </section>
        {counts.length > 1 && !conversationView && <section className="upload-card" aria-labelledby="activity-breakdown">
          <h2 id="activity-breakdown">Activity by action</h2>
          <ul className="activity-bars">
            {[...counts].sort((a, b) => b.count - a.count).map(item => <li key={item.action}>
              <span>{label(item.action)}</span><strong>{item.count}</strong>
              <span aria-hidden="true" className="activity-bar"><span style={{ width: `${item.count / biggest * 100}%` }} /></span>
            </li>)}
          </ul>
        </section>}
        <section className="upload-card" aria-labelledby="recent-activity">
          <div className="version-heading"><h2 id="recent-activity">{conversationView ? "Recent conversations" : "Recent activity"}</h2>
            <span className="source-meta">{data.entries.length} of {selectedCount} shown</span></div>
          {data.entries.length ? <div className="activity-table-wrap"><table className="activity-table">
            <thead><tr><th scope="col">{conversationView ? 'Last activity' : 'Date'}</th>{!admin && <th scope="col">Workspace</th>}
              {!conversationView && <th scope="col">Action</th>}
              <th scope="col">{conversationView ? 'Conversation' : 'Item'}</th>
              {!conversationView && <th scope="col">Recorded result</th>}
              {showTransactions && <th scope="col">Fabric transaction</th>}
              <th scope="col">Open</th></tr></thead>
            <tbody>{data.entries.map((entry, index) => <tr key={`${entry.occurred_at}-${index}`}>
              <td>{new Date(entry.occurred_at).toLocaleString('en-GB')}</td>
              {!admin && <td>{entry.workspace_id ? data.workspaces.find(item => item.workspace_id === entry.workspace_id)?.name ?? entry.workspace_id : 'Administration'}</td>}
              {!conversationView && <td>{label(entry.action)}</td>}
              <td>{entry.target}</td>
              {!conversationView && <>
                <td><span className="activity-result">{label(entry.result)}</span></td>
              </>}
              {showTransactions && <td>{entry.tx_id ? <code>{entry.tx_id}</code> : '—'}</td>}
              <td>{entry.workspace_id && entry.conversation_id && <button className="outline-button activity-open"
                onClick={() => onOpenConversation(entry.workspace_id!, entry.conversation_id!)}>
                Open conversation <ArrowUpRight size={14} />
              </button>}</td>
            </tr>)}</tbody>
          </table></div> : <p className="source-meta">No matching activity.</p>}
        </section>
      </>}
    </div>
  </main>;
}
