import { useEffect, useState } from 'react';
import { CreateAccountDialog, userError } from './CreateAccountDialog';
import type { Account } from './CreateAccountDialog';
import { LoaderCircle, UserPlus, Users } from 'lucide-react';

export function AdminUsers({ onBusy, managersOnly = false }: { managersOnly?: boolean; onBusy: (busy: boolean) => void }) {
  const [creating, setCreating] = useState(false);
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [requestPending, setRequestPending] = useState(false);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([
      fetch('/api/admin/users', options),
      fetch('/api/admin/workspaces', options),
      managersOnly ? null : fetch('/api/admin/audit-access', options),
    ]).then(async ([users, workspaces, audit]) => {
      if (!users.ok) throw new Error(userError(users.status));
      if (!workspaces.ok || (audit && !audit.ok)) throw new Error('Could not load account roles. Try reloading the page.');
      const [accounts, workspaceDirectory, auditDirectory] = await Promise.all([
        users.json(), workspaces.json(), audit ? audit.json() : { auditors: [] },
      ]);
      if (!Array.isArray(accounts) || !Array.isArray(workspaceDirectory.workspaces) || !Array.isArray(auditDirectory.auditors)) {
        throw new Error('The account directory is invalid.');
      }
      const owners = new Set<string>(workspaceDirectory.workspaces.map((workspace: { owner_id: string }) => workspace.owner_id));
      const auditors = new Set<string>(auditDirectory.auditors.map((auditor: { user_id: string }) => auditor.user_id));
      if (!controller.signal.aborted) {
        setAccounts(accounts.filter((account: Account) => {
          const manager = account.is_workspace_manager || owners.has(account.user_id);
          return managersOnly ? manager : !manager && !auditors.has(account.user_id);
        }));
      }
    }).catch((failure: Error) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [managersOnly]);

  async function save(userId: string, active: boolean) {
    setError('');
    setNotice('');
    setRequestPending(true);
    onBusy(true);
    try {
      const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ is_active: active }),
      });
      if (!response.ok) throw new Error(userError(response.status));
      const account: Account = await response.json();
      updateAccount(account);
      setNotice(`Account ${account.user_id} ${account.is_active ? 'enabled' : 'disabled'}.`);
      setConfirmation(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save this account.');
    } finally {
      setRequestPending(false);
      onBusy(false);
    }
  }

  function updateAccount(account: Account) {
    setAccounts((previous) => [
      ...(previous ?? []).filter((item) => item.user_id !== account.user_id), account,
    ].sort((a, b) => a.user_id.localeCompare(b.user_id)));
  }

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Users size={18} /><h1>{managersOnly ? 'Manager access' : 'User accounts'}</h1></div>
      <button className="upload-submit admin-primary-action" disabled={!accounts || requestPending}
        onClick={() => { setError(''); setCreating(true); }}><UserPlus size={16} /> {managersOnly ? 'Create manager account' : 'Create account'}</button>
    </header>
    <div className="documents-content">
      {!creating && error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!accounts && !error && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading accounts…</p>}
      {accounts && <>
        {creating && <CreateAccountDialog manager={managersOnly} onBusy={onBusy} onClose={() => setCreating(false)} onCreated={account => {
          updateAccount(account);
          setNotice(managersOnly ? `Manager account ${account.user_id} created. Assign it from Workspaces.` : `Account ${account.user_id} created.`);
          setCreating(false);
        }} />}
        <section className="upload-card document-list" aria-labelledby="account-list">
          <h2 id="account-list">{managersOnly ? 'Manager accounts' : 'Users'}</h2>
          <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th scope="col">Account</th><th scope="col">Account role</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>
            {accounts.length === 0 && <tr><td colSpan={4}>No accounts to display.</td></tr>}
            {accounts.map(account => <tr key={account.user_id}>
              <th scope="row">{account.user_id}</th>
              <td>{account.is_system_admin ? 'System Administrator' : managersOnly ? 'Workspace Manager' : 'Standard account'}</td>
              <td><span className={`table-status table-status-${account.is_active ? 'approved' : 'revoked'}`}>{account.is_active ? 'Active' : 'Disabled'}</span></td>
              <td>
              {!account.is_system_admin && (confirmation === account.user_id ? <div className="review-actions">
                <button className="outline-button revoke-action" disabled={requestPending}
                  onClick={() => void save(account.user_id, false)}>Confirm disable</button>
                <button className="outline-button" disabled={requestPending} onClick={() => setConfirmation(null)}>Cancel</button>
              </div> : <button className="outline-button" disabled={requestPending}
                aria-label={`${account.is_active ? 'Disable' : 'Enable'} ${account.user_id}`}
                onClick={() => account.is_active
                  ? setConfirmation(account.user_id)
                  : void save(account.user_id, true)}>
                {account.is_active ? 'Disable' : 'Enable'}
              </button>)}
              </td>
            </tr>)}
          </tbody></table></div>
        </section>
      </>}
    </div>
  </main>;
}
