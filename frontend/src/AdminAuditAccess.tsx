import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck } from 'lucide-react';
import { RoleTransactionDialog, roleReasons } from './RoleHistory';
import type { RoleChange } from './RoleHistory';
import { WorkspaceDialog } from './WorkspaceDialog';

type Mandate = { user_id: string; status: 'ACTIVE' | 'REVOKED'; assigned_at: string };
type Directory = { auditors: Mandate[]; accounts: string[]; history: RoleChange[]; workspaces: { workspace_id: string; name: string }[] };

export function AdminAuditAccess({ onBusy, onChanged }: { onBusy: (busy: boolean) => void; onChanged: () => void }) {
  const [directory, setDirectory] = useState<Directory>();
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('all');
  const [workspace, setWorkspace] = useState('');
  const [mode, setMode] = useState<'assign' | 'remove' | null>(null);
  const [account, setAccount] = useState('');
  const [newAccount, setNewAccount] = useState(false);
  const [password, setPassword] = useState('');
  const [reason, setReason] = useState('AUDIT_MANDATE');
  const [transaction, setTransaction] = useState<RoleChange>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [reload, setReload] = useState(0);
  const endpoint = '/api/admin/audit-access';

  useEffect(() => {
    const controller = new AbortController();
    fetch(endpoint, { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('Could not load audit access.');
      return response.json();
    }).then(result => { if (!controller.signal.aborted) setDirectory(result); })
      .catch(() => { if (!controller.signal.aborted) setError('Could not load audit access from Fabric.'); });
    return () => controller.abort();
  }, [reload]);

  function open(action: 'assign' | 'remove', user = '') {
    setMode(action);
    setAccount(user);
    setNewAccount(false);
    setPassword('');
    setReason(action === 'assign' ? 'AUDIT_MANDATE' : 'ACCESS_REVIEW');
    setError('');
    setNotice('');
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const active = mode === 'assign';
    const userId = account.trim();
    if (!userId || !reason || pending) return;
    setPending(true);
    onBusy(true);
    setError('');
    try {
      if (active && newAccount) {
        const response = await fetch('/api/admin/users', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_id: userId, password }),
        });
        if (!response.ok) throw new Error(response.status === 409 ? 'This account already exists.' : 'Could not create the account.');
        setDirectory(previous => previous && { ...previous, accounts: [...previous.accounts, userId] });
        setNewAccount(false);
        setPassword('');
      }
      const response = await fetch(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId, active, reason }),
      });
      if (!response.ok) throw new Error(response.status === 409
        ? 'Choose a dedicated audit account without an active operational role.' : 'Could not update the global mandate.');
      setNotice(active ? `${userId} now has audit access to all active workspaces.` : `Global audit access removed for ${userId}.`);
      setMode(null);
      setReload(value => value + 1);
      onChanged();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not update audit access.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const term = query.trim().toLowerCase();
  const matchingWorkspace = directory?.workspaces.some(item => (!workspace || workspace === item.workspace_id)
    && item.name.toLowerCase().includes(term));
  const workspaceAvailable = !workspace || directory?.workspaces.some(item => item.workspace_id === workspace);
  const rows = directory?.auditors.filter(item =>
    workspaceAvailable && (status === 'all' || item.status === status) && (matchingWorkspace || item.user_id.toLowerCase().includes(term))) ?? [];
  const eligible = directory?.accounts.filter(user => !directory.auditors.some(item => item.user_id === user && item.status === 'ACTIVE')) ?? [];
  const visibleUsers = new Set(rows.map(row => row.user_id));

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><ShieldCheck size={18} /><h1>Audit access</h1></div>
      <button className="outline-button" disabled={!directory || pending} onClick={() => open('assign')}>Assign auditor</button>
    </header>
    <div className="documents-content">
      {!mode && error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!directory && !error && <p role="status">Loading audit access…</p>}
      {directory && <>
        <section className="upload-card" aria-label="Audit access filters">
          <div className="admin-filters">
            <label>Search<input placeholder="Account or workspace" value={query} onChange={event => setQuery(event.target.value)} /></label>
            <label>Workspace<select className="workspace-select" value={workspace} onChange={event => setWorkspace(event.target.value)}>
              <option value="">All workspaces</option>{directory.workspaces.map(item => <option key={item.workspace_id} value={item.workspace_id}>{item.name}</option>)}
            </select></label>
            <label>Status<select className="workspace-select" value={status} onChange={event => setStatus(event.target.value)}>
              <option value="all">All statuses</option><option value="ACTIVE">Active</option><option value="REVOKED">Revoked</option>
            </select></label>
          </div>
        </section>
        <section className="upload-card" aria-labelledby="auditors">
          <h2 id="auditors">Auditors</h2>
          {rows.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th scope="col">Account</th><th scope="col">Role</th><th scope="col">Scope</th>
              <th scope="col">Assigned</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>{rows.map(row => <tr key={row.user_id}>
              <th scope="row">{row.user_id}</th><td>Auditor</td><td>All active workspaces</td>
              <td>{new Date(row.assigned_at).toLocaleDateString('en-GB')}</td>
              <td><span className={`table-status table-status-${row.status === 'ACTIVE' ? 'approved' : 'revoked'}`}>{row.status === 'ACTIVE' ? 'Active' : 'Revoked'}</span></td>
              <td>{row.status === 'ACTIVE' && <button className="outline-button" onClick={() => open('remove', row.user_id)}>Remove audit access</button>}</td>
            </tr>)}</tbody></table></div> : <p className="source-meta">No matching audit mandates.</p>}
        </section>
        <section className="upload-card" aria-labelledby="audit-history">
          <h2 id="audit-history">Audit access history</h2>
          <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th scope="col">Date</th><th scope="col">Account</th><th scope="col">Decision</th><th scope="col">Fabric evidence</th></tr></thead>
            <tbody>{[...directory.history].reverse().filter(row => visibleUsers.has(row.user_id)).map(row => <tr key={row.tx_id}>
              <td>{new Date(row.recorded_at).toLocaleString('en-GB')}</td><th scope="row">{row.user_id}</th>
              <td>{row.new_role ? 'Granted' : 'Revoked'}</td>
              <td><button className="outline-button" onClick={() => setTransaction(row)}>Transaction details</button></td>
            </tr>)}</tbody></table></div>
        </section>
      </>}
      {mode && <WorkspaceDialog label={mode === 'assign' ? 'Assign auditor' : 'Remove audit access'} busy={pending} onClose={() => setMode(null)}>
        <div className="version-heading"><h2>{mode === 'assign' ? 'Assign auditor' : 'Remove audit access'}</h2>
          <button className="outline-button" disabled={pending} onClick={() => setMode(null)}>Close</button></div>
        <form className="upload-form review-form" onSubmit={save}>
          {mode === 'assign' && <label>Account type<select className="workspace-select" value={newAccount ? 'new' : 'existing'} disabled={pending}
            onChange={event => { setNewAccount(event.target.value === 'new'); setAccount(''); }}>
            <option value="existing">Existing account</option><option value="new">Create account</option>
          </select></label>}
          {mode === 'assign' && (newAccount ? <>
            <label>Account ID<input required maxLength={128} value={account} disabled={pending} onChange={event => setAccount(event.target.value)} /></label>
            <label>Initial password<input type="password" autoComplete="new-password" required minLength={12} maxLength={256}
              value={password} disabled={pending} onChange={event => setPassword(event.target.value)} /></label>
          </> : <label>Account<select className="workspace-select" required value={account} disabled={pending} onChange={event => setAccount(event.target.value)}>
            <option value="">Select an account</option>{eligible.map(user => <option key={user}>{user}</option>)}
          </select></label>)}
          <label>Reason<select className="workspace-select" value={reason} disabled={pending} onChange={event => setReason(event.target.value)}>
            {Object.entries(roleReasons).filter(([key]) => ['AUDIT_MANDATE', 'ACCESS_REVIEW', 'OFFBOARDING'].includes(key))
              .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          {account && <p><strong>{account} → Auditor → All active workspaces</strong></p>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className={mode === 'assign' ? 'upload-submit' : 'outline-button revoke-action'} disabled={pending || !account.trim()}>
            {mode === 'assign' ? 'Grant audit access' : 'Confirm removal'}</button>
        </form>
      </WorkspaceDialog>}
      {transaction && <RoleTransactionDialog selected={transaction} onClose={() => setTransaction(undefined)} />}
    </div>
  </main>;
}
