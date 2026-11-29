import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { WorkspaceDialog } from './WorkspaceDialog';
import { LoaderCircle, UserPlus, Users } from 'lucide-react';

type Account = { user_id: string; is_active: boolean; is_system_admin: boolean; is_workspace_manager: boolean };

function userError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'System administrator access is required.';
  if (status === 409) return 'An account with this ID already exists.';
  if (status === 422) return 'Enter a valid account ID and a password of at least 12 characters.';
  return 'Could not complete the account request. Try again.';
}

export function AdminUsers({ onBusy }: { onBusy: (busy: boolean) => void }) {
  const [creating, setCreating] = useState<'standard' | 'manager' | null>(null);
  const managerAccount = creating === 'manager';
  const createLabel = managerAccount ? 'Create manager account' : 'Create account';
  const [auditors, setAuditors] = useState<string[]>([]);
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [userId, setUserId] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [requestPending, setRequestPending] = useState(false);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/admin/users', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(userError(response.status));
        return response.json();
      })
      .then((result: Account[]) => {
        if (!Array.isArray(result)) throw new Error('The account list is invalid.');
        if (!controller.signal.aborted) setAccounts(result);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    fetch('/api/admin/audit-access', { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(result => {
        if (result && !controller.signal.aborted) setAuditors(result.auditors
          .filter((item: { status: string }) => item.status === 'ACTIVE').map((item: { user_id: string }) => item.user_id));
      }).catch(() => {});
    return () => controller.abort();
  }, []);

  async function save(endpoint: string, method: 'POST' | 'PATCH', body: object) {
    setError('');
    setNotice('');
    setRequestPending(true);
    onBusy(true);
    try {
      const response = await fetch(endpoint, {
        method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(userError(response.status));
      const account: Account = await response.json();
      setAccounts((previous) => [
        ...(previous ?? []).filter((item) => item.user_id !== account.user_id), account,
      ].sort((a, b) => a.user_id.localeCompare(b.user_id)));
      if (method === 'POST') {
        setUserId('');
        setCreating(null);
        setNotice(`Account ${account.user_id} created.`);
      } else {
        setNotice(`Account ${account.user_id} ${account.is_active ? 'enabled' : 'disabled'}.`);
      }
      setConfirmation(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save this account.');
    } finally {
      setRequestPending(false);
      onBusy(false);
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestPending) return;
    void save('/api/admin/users', 'POST', { user_id: userId.trim(), password, is_workspace_manager: managerAccount });
    setPassword('');
  }

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Users size={18} /><h1>User accounts</h1></div>
      <div className="admin-account-actions">
        <button className="outline-button" disabled={!accounts || requestPending}
          onClick={() => { setError(''); setCreating('manager'); }}><UserPlus size={16} /> Create manager account</button>
        <button className="upload-submit admin-primary-action" disabled={!accounts || requestPending}
          onClick={() => { setError(''); setCreating('standard'); }}><UserPlus size={16} /> Create account</button>
      </div>
    </header>
    <div className="documents-content">
      {!creating && error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!accounts && !error && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading accounts…</p>}
      {accounts && <>
        {creating && <WorkspaceDialog label={createLabel} busy={requestPending} onClose={() => { setCreating(null); setPassword(''); }}>
          <div className="version-heading"><h2>{createLabel}</h2>
            <button className="outline-button" disabled={requestPending} onClick={() => { setCreating(null); setPassword(''); }}>Close</button></div>
          {error && <p className="error" role="alert">{error}</p>}
          <form className="upload-form review-form" onSubmit={create}>
            <label>Account ID<input required value={userId} disabled={requestPending}
              pattern={"[a-zA-Z0-9][a-zA-Z0-9_.@\\-]*"} maxLength={128}
              onChange={(event) => setUserId(event.target.value)} /></label>
            <label>Initial password<input type="password" required minLength={12} maxLength={256}
              autoComplete="new-password" value={password} disabled={requestPending}
              onChange={(event) => setPassword(event.target.value)} /></label>
            <p>Workspace access is assigned separately.</p>
            <button className="upload-submit" disabled={requestPending || !userId.trim() || password.length < 12}>
              <UserPlus size={17} /> {createLabel}
            </button>
          </form>
        </WorkspaceDialog>}
        <section className="upload-card document-list" aria-labelledby="account-list">
          <h2 id="account-list">Users</h2>
          <div className="activity-table-wrap"><table className="activity-table workspace-table">
            <thead><tr><th scope="col">Account</th><th scope="col">Account role</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>
            {accounts.map(account => <tr key={account.user_id}>
              <th scope="row">{account.user_id}</th>
              <td>{account.is_system_admin ? 'System Administrator' : auditors.includes(account.user_id) ? 'Auditor' : account.is_workspace_manager ? 'Workspace Manager' : 'Standard account'}</td>
              <td><span className={`table-status table-status-${account.is_active ? 'approved' : 'revoked'}`}>{account.is_active ? 'Active' : 'Disabled'}</span></td>
              <td>
              {!account.is_system_admin && (confirmation === account.user_id ? <div className="review-actions">
                <button className="outline-button revoke-action" disabled={requestPending}
                  onClick={() => void save(`/api/admin/users/${encodeURIComponent(account.user_id)}`, 'PATCH', { is_active: false })}>Confirm disable</button>
                <button className="outline-button" disabled={requestPending} onClick={() => setConfirmation(null)}>Cancel</button>
              </div> : <button className="outline-button" disabled={requestPending}
                aria-label={`${account.is_active ? 'Disable' : 'Enable'} ${account.user_id}`}
                onClick={() => account.is_active
                  ? setConfirmation(account.user_id)
                  : void save(`/api/admin/users/${encodeURIComponent(account.user_id)}`, 'PATCH', { is_active: true })}>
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
