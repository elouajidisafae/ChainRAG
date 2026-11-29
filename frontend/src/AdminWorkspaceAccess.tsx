import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { RoleHistory, roleReasons } from './RoleHistory';
import { WorkspaceDialog } from './WorkspaceDialog';

type Access = {
  owner_id: string;
  available_accounts: string[];
};

export function AdminWorkspaceAccess({ workspace, name, onClose, onChanged, onBusy }: {
  workspace: string; name: string; onClose: () => void;
  onChanged: (owner: string) => void; onBusy: (busy: boolean) => void;
}) {
  const [access, setAccess] = useState<Access>();
  const [account, setAccount] = useState('');
  const [reason, setReason] = useState('');
  const role = 'Workspace Manager';
  const [pending, setPending] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const endpoint = `/api/admin/workspaces/${encodeURIComponent(workspace)}/access`;

  useEffect(() => {
    const controller = new AbortController();
    fetch(endpoint, { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('Could not load workspace assignments.');
      return response.json();
    }).then(result => { if (!controller.signal.aborted) setAccess(result); })
      .catch(() => { if (!controller.signal.aborted) setError('Could not load workspace assignments.'); });
    return () => controller.abort();
  }, [endpoint, revision]);

  async function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !account || !reason) return;
    setPending(true);
    onBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: account, role, active: true, reason }),
      });
      if (!response.ok) throw new Error(response.status === 409
        ? 'Fabric rejected this assignment. Check the existing workspace role or deployed chaincode.'
        : 'Could not update workspace access.');
      setNotice(`${account} is now the Workspace Manager.`);
      setAccount('');
      setReason('');
      onChanged(account);
      setRevision(value => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update workspace access.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  return <WorkspaceDialog label="Manage workspace manager" busy={pending} onClose={onClose}>
    <div className="version-heading"><div><h2>Manage workspace manager</h2><p className="source-meta">{name}</p></div>
      <button className="outline-button" disabled={pending} onClick={onClose}>Close</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="decision-notice" role="status">{notice}</p>}
    {!access && !error && <p role="status">Loading assignments…</p>}
    {access && <>
      <dl className="version-evidence"><div><dt>Workspace manager</dt><dd>{access.owner_id}</dd></div></dl>
      <form className="upload-form review-form" onSubmit={assign}>
        <label>Account<select required value={account} disabled={pending} className="workspace-select" onChange={event => setAccount(event.target.value)}>
          <option value="">Select a manager account</option>
          {access.available_accounts.map(user => <option key={user}>{user}</option>)}
        </select></label>
        <p className="source-meta">The new Workspace Manager takes over this workspace. The previous manager loses access.</p>
        <label>Reason<select required className="workspace-select" value={reason} disabled={pending} onChange={event => setReason(event.target.value)}>
          <option value="">Select a reason</option>
          {Object.entries(roleReasons).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
        {account && <p className="source-meta"><strong>{account} → {role} → {name}</strong></p>}
        <button className="upload-submit" disabled={!account || !reason || pending}>Replace manager</button>
      </form>
    </>}
    <RoleHistory workspace={workspace} revision={revision} role={role} />
  </WorkspaceDialog>;
}
