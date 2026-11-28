import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { RoleHistory, roleReasons } from './RoleHistory';
import { WorkspaceDialog } from './WorkspaceDialog';

type Role = 'Workspace Manager' | 'Auditor';
type Access = {
  owner_id: string;
  available_accounts: string[];
  auditors: { user_id: string; assigned_at: string; status: string }[];
};

export function AdminWorkspaceAccess({ workspace, name, onClose, onChanged, onBusy }: {
  workspace: string; name: string; onClose: () => void;
  onChanged: (owner?: string) => void; onBusy: (busy: boolean) => void;
}) {
  const [access, setAccess] = useState<Access>();
  const [account, setAccount] = useState('');
  const [reason, setReason] = useState('');
  const [role, setRole] = useState<Role>('Auditor');
  const [pending, setPending] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [remove, setRemove] = useState('');
  const [removalReason, setRemovalReason] = useState('');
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

  async function change(user: string, selectedRole: Role, active: boolean) {
    const decisionReason = active ? reason : removalReason;
    if (pending || !user || !decisionReason) return;
    setPending(true);
    onBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: user, role: selectedRole, active, reason: decisionReason }),
      });
      if (!response.ok) throw new Error(response.status === 409
        ? 'Fabric rejected this assignment. Check the existing workspace role or deployed chaincode.'
        : 'Could not update workspace access.');
      setNotice(active ? `${user} is now ${selectedRole}.` : `Audit access removed for ${user}.`);
      setRemove('');
      setAccount('');
      setReason('');
      onChanged(selectedRole === 'Workspace Manager' ? user : undefined);
      setRevision(value => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update workspace access.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void change(account, role, true);
  }

  return <WorkspaceDialog label="Manage workspace access" busy={pending} onClose={onClose}>
    <div className="version-heading"><div><h2>Manage workspace access</h2><p className="source-meta">{name}</p></div>
      <button className="outline-button" disabled={pending} onClick={onClose}>Close</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="decision-notice" role="status">{notice}</p>}
    {!access && !error && <p role="status">Loading assignments…</p>}
    {access && <>
      <dl className="version-evidence"><div><dt>Workspace manager</dt><dd>{access.owner_id}</dd></div></dl>
      <form className="upload-form review-form" onSubmit={assign}>
        <label>Account<select required value={account} disabled={pending} className="workspace-select" onChange={event => setAccount(event.target.value)}>
          <option value="">Select an account</option>
          {access.available_accounts.map(user => <option key={user}>{user}</option>)}
        </select></label>
        <label>Role<select value={role} disabled={pending} className="workspace-select" onChange={event => setRole(event.target.value as Role)}>
          <option>Auditor</option><option>Workspace Manager</option>
        </select></label>
        <p className="source-meta">{role === 'Auditor' ? 'Can verify audit evidence for this workspace.'
          : 'Manages members and document reviews. Replacing the current manager removes their workspace access.'}</p>
        <label>Reason<select required className="workspace-select" value={reason} disabled={pending} onChange={event => setReason(event.target.value)}>
          <option value="">Select a reason</option>
          {Object.entries(roleReasons).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
        {account && <p className="source-meta"><strong>{account} → {role} → {name}</strong></p>}
        <button className="upload-submit" disabled={!account || !reason || pending}>{role === 'Auditor' ? 'Grant audit access' : 'Replace manager'}</button>
      </form>
      <h3 className="audit-access-heading">Audit access</h3>
      {access.auditors.length === 0 ? <p className="source-meta">No audit assignments.</p>
        : <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th scope="col">Account</th><th scope="col">Assigned</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
          <tbody>{access.auditors.map(auditor => <tr key={auditor.user_id}>
            <th scope="row">{auditor.user_id}</th><td>{new Date(auditor.assigned_at).toLocaleDateString('en-GB')}</td>
            <td><span className={`table-status table-status-${auditor.status === 'ACTIVE' ? 'approved' : 'revoked'}`}>
              {auditor.status === 'ACTIVE' ? 'Active' : 'Revoked'}
            </span></td>
            <td>{auditor.status === 'ACTIVE' && (remove === auditor.user_id
              ? <div className="review-actions">
                <select aria-label="Audit access removal reason" className="workspace-select" value={removalReason} disabled={pending}
                  onChange={event => setRemovalReason(event.target.value)}>
                  <option value="">Select a reason</option><option value="AUDIT_MANDATE">Audit mandate</option>
                  <option value="ACCESS_REVIEW">Access review</option><option value="OFFBOARDING">Offboarding</option>
                </select>
                <button className="outline-button revoke-action" disabled={pending || !removalReason}
                onClick={() => void change(auditor.user_id, 'Auditor', false)}>Confirm removal</button>
                <button className="outline-button" disabled={pending} onClick={() => setRemove('')}>Cancel</button></div>
              : <button className="outline-button" disabled={pending} onClick={() => { setRemove(auditor.user_id); setRemovalReason(''); }}>Remove audit access</button>)}</td>
          </tr>)}</tbody></table></div>}
    </>}
    <RoleHistory workspace={workspace} revision={revision} />
  </WorkspaceDialog>;
}
