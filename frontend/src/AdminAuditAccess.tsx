import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck } from 'lucide-react';
import { RoleTransactionDialog } from './RoleHistory';
import type { RoleChange } from './RoleHistory';
import { WorkspaceDialog } from './WorkspaceDialog';

type Mandate = { user_id: string; status: 'ACTIVE' | 'REVOKED'; assigned_at: string };
type Directory = { auditors: Mandate[]; history: RoleChange[] };

export function AdminAuditAccess({ onBusy, onChanged }: { onBusy: (busy: boolean) => void; onChanged: () => void }) {
  const [directory, setDirectory] = useState<Directory>();
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('all');
  const [mode, setMode] = useState<'assign' | 'remove' | null>(null);
  const [account, setAccount] = useState('');
  const [createdAccount, setCreatedAccount] = useState('');
  const [password, setPassword] = useState('');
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
    setAccount(action === 'assign' ? createdAccount : user);
    setPassword('');
    setError('');
    setNotice('');
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const active = mode === 'assign';
    const userId = account.trim();
    if (!userId || pending || (active && !createdAccount && password.length < 12)) return;
    setPending(true);
    onBusy(true);
    setError('');
    let accountCreated = Boolean(active && createdAccount);
    try {
      if (active && !accountCreated) {
        const response = await fetch('/api/admin/users', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_id: userId, password }),
        });
        if (!response.ok) throw new Error(response.status === 409 ? 'This account already exists.' : 'Could not create the account.');
        accountCreated = true;
        setCreatedAccount(userId);
        setPassword('');
      }
      const response = await fetch(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId, active, reason: "AUDIT_MANDATE" }),
      });
      if (!response.ok) throw new Error(response.status === 409
        ? 'Choose a dedicated audit account without an active operational role.' : 'Could not update the global mandate.');
      setNotice(active ? `${userId} now has audit access to all active workspaces.` : `Global audit access removed for ${userId}.`);
      if (active) setCreatedAccount('');
      setMode(null);
      setReload(value => value + 1);
      onChanged();
    } catch (problem) {
      const message = problem instanceof Error ? problem.message : 'Could not update audit access.';
      setError(accountCreated ? `Account ${userId} was created. Retry granting the mandate. ${message}` : message);
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const term = query.trim().toLowerCase();
  const rows = directory?.auditors.filter(item =>
    (status === 'all' || item.status === status) && item.user_id.toLowerCase().includes(term)) ?? [];
  const visibleUsers = new Set(rows.map(row => row.user_id));

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><ShieldCheck size={18} /><h1>Audit access</h1></div>
      <button className="upload-submit admin-primary-action" disabled={!directory || pending} onClick={() => open('assign')}>{createdAccount ? 'Finish granting audit access' : 'Create auditor account'}</button>
    </header>
    <div className="documents-content">
      {!mode && error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!directory && !error && <p role="status">Loading audit access…</p>}
      {directory && <>
        <section className="upload-card" aria-label="Audit access filters">
          <div className="admin-filters">
            <label>Search<input placeholder="Search by account" value={query} onChange={event => setQuery(event.target.value)} /></label>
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
      {mode && <WorkspaceDialog label={mode === 'assign' ? 'Create auditor account' : 'Remove audit access'} busy={pending} onClose={() => setMode(null)}>
        <div className="version-heading"><h2>{mode === 'assign' ? 'Create auditor account' : 'Remove audit access'}</h2>
          <button className="outline-button" disabled={pending} onClick={() => setMode(null)}>Close</button></div>
        <form className="upload-form review-form" onSubmit={save}>
          {mode === 'assign' && !createdAccount && <>
            <label>Account ID<input required maxLength={128} pattern={"[a-zA-Z0-9][a-zA-Z0-9_.@\\-]*"}
              value={account} disabled={pending} onChange={event => setAccount(event.target.value)} /></label>
            <label>Initial password<input type="password" autoComplete="new-password" required minLength={12} maxLength={256}
              value={password} disabled={pending} onChange={event => setPassword(event.target.value)} /></label>
          </>}
          <p>Reason <strong>Audit mandate</strong></p>
          {account && <p><strong>{account} → Auditor → All active workspaces</strong></p>}
          {error && <p className="error" role="alert">{error}</p>}
          <button className={mode === 'assign' ? 'upload-submit' : 'outline-button revoke-action'} disabled={pending || !account.trim() || (mode === 'assign' && !createdAccount && password.length < 12)}>
            {mode === 'assign' ? (createdAccount ? 'Retry granting audit access' : 'Create account and grant audit access') : 'Confirm removal'}</button>
        </form>
      </WorkspaceDialog>}
      {transaction && <RoleTransactionDialog selected={transaction} onClose={() => setTransaction(undefined)} />}
    </div>
  </main>;
}
