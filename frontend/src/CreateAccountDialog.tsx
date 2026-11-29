import { useState } from 'react';
import type { FormEvent } from 'react';
import { UserPlus } from 'lucide-react';
import { WorkspaceDialog } from './WorkspaceDialog';

export type Account = { user_id: string; is_active: boolean; is_system_admin: boolean; is_workspace_manager: boolean };

export function userError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'System administrator access is required.';
  if (status === 409) return 'An account with this ID already exists.';
  if (status === 422) return 'Enter a valid account ID and a password of at least 12 characters.';
  return 'Could not complete the account request. Try again.';
}

export function CreateAccountDialog({ manager = false, onBusy, onClose, onCreated }: {
  manager?: boolean;
  onBusy: (busy: boolean) => void;
  onClose: () => void;
  onCreated: (account: Account) => void;
}) {
  const createLabel = manager ? 'Create manager account' : 'Create account';
  const [userId, setUserId] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [requestPending, setRequestPending] = useState(false);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestPending) return;
    setError('');
    setRequestPending(true);
    onBusy(true);
    try {
      const response = await fetch('/api/admin/users', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId.trim(), password, is_workspace_manager: manager }),
      });
      if (!response.ok) throw new Error(userError(response.status));
      onCreated(await response.json());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not create this account.');
    } finally {
      setPassword('');
      setRequestPending(false);
      onBusy(false);
    }
  }

  return <WorkspaceDialog label={createLabel} busy={requestPending} onClose={onClose}>
    <div className="version-heading"><h2>{createLabel}</h2>
      <button className="outline-button" disabled={requestPending} onClick={onClose}>Close</button></div>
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
  </WorkspaceDialog>;
}
