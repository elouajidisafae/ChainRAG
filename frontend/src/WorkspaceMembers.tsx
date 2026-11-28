import { useEffect, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { RoleHistory, roleReasons } from './RoleHistory';
import { LoaderCircle, UserPlus, Users } from 'lucide-react';

type Role = 'Document Manager' | 'End User';
type Member = { user_id: string; role: string; status: string; can_manage: boolean };
type Directory = { owner_id: string; members: Member[]; available_accounts: string[] };

function memberError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'Workspace Manager access is required.';
  if (status === 422) return 'Choose an active account and a valid workspace role.';
  return 'Could not complete the request. Check the Fabric gateway and try again.';
}

export function WorkspaceMembers({ workspace, workspaceControl, onBusy }: {
  workspace: string;
  workspaceControl: ReactNode;
  onBusy: (busy: boolean) => void;
}) {
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [account, setAccount] = useState('');
  const [reason, setReason] = useState('');
  const [role, setRole] = useState<Role>('End User');
  const [pending, setPending] = useState(false);
  const [removalReason, setRemovalReason] = useState('');
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const base = `/api/workspaces/${encodeURIComponent(workspace)}/members`;

  useEffect(() => {
    const controller = new AbortController();
    fetch(base, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(memberError(response.status));
        return response.json();
      })
      .then((result: Directory) => {
        if (!Array.isArray(result.members) || !Array.isArray(result.available_accounts)) {
          throw new Error('The membership list is invalid.');
        }
        if (!controller.signal.aborted) setDirectory(result);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) { setDirectory(null); setError(failure.message); }
      });
    return () => controller.abort();
  }, [base, revision]);

  async function changeMembership(userId: string, nextRole?: Role) {
    const decisionReason = nextRole ? reason : removalReason;
    if (!userId || !decisionReason || pending) return;
    setPending(true);
    onBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(nextRole ? base : `${base}/revoke`, {
        method: nextRole ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(nextRole ? { user_id: userId, role: nextRole, reason: decisionReason } : { user_id: userId, reason: decisionReason }),
      });
      if (!response.ok) throw new Error(memberError(response.status));
      const result = await response.json();
      if (result.status !== (nextRole ? 'ACTIVE' : 'REVOKED')) {
        throw new Error('Fabric did not confirm the membership change.');
      }
      setNotice(nextRole ? `${userId} now has the ${nextRole} role.` : `Access removed for ${userId}.`);
      setConfirmation(null);
      setAccount('');
      setReason('');
      setRevision((value) => value + 1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not change this membership.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void changeMembership(account, role);
  }

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Users size={18} /><h1>Workspace members</h1></div>{workspaceControl}</header>
    <div className="documents-content">
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!directory && !error && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading members…</p>}
      {directory && <>
        <section className="upload-card" aria-labelledby="assign-member">
          <div className="upload-heading"><div><h2 id="assign-member">Assign a workspace role</h2><p>Workspace manager: {directory.owner_id}</p></div></div>
          <form className="upload-form review-form member-assignment" onSubmit={assign}>
            <label>Account<select id="member-account" className="workspace-select" required value={account} disabled={pending}
              onChange={(event) => setAccount(event.target.value)}>
              <option value="">Select an account</option>
              {directory.available_accounts.map((item) => <option key={item} value={item}>{item}</option>)}
            </select></label>
            <label>Role<select id="member-role" className="workspace-select" value={role} disabled={pending}
              onChange={(event) => setRole(event.target.value as Role)}>
              <option>End User</option>
              <option>Document Manager</option>
            </select></label>
            <label>Reason<select required className="workspace-select" value={reason} disabled={pending} onChange={event => setReason(event.target.value)}>
              <option value="">Select a reason</option>
              {Object.entries(roleReasons).filter(([key]) => key !== 'AUDIT_MANDATE').map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select></label>
            <button className="upload-submit" disabled={pending || !account || !reason}>
              <UserPlus size={17} /> {pending ? 'Saving…' : 'Assign role'}
            </button>
          </form>
        </section>
        <section className="upload-card document-list" aria-labelledby="membership-list">
          <h2 id="membership-list">Members</h2>
          <dl className="workspace-metrics" aria-label="Member statistics">
            <div><dt>Members</dt><dd>{directory.members.length}</dd></div>
            <div className="metric-approved"><dt>Active</dt><dd>{directory.members.filter(member => member.status === 'ACTIVE').length}</dd></div>
            <div className="metric-revoked"><dt>Access removed</dt><dd>{directory.members.filter(member => member.status === 'REVOKED').length}</dd></div>
          </dl>
          {directory.members.length === 0 ? <p className="list-empty">No members found.</p>
            : <div className="activity-table-wrap"><table className="activity-table workspace-table">
              <thead><tr><th scope="col">Account</th><th scope="col">Role</th><th scope="col">Status</th>
                <th scope="col" className="table-action">Actions</th></tr></thead><tbody>
            {directory.members.map((member) => <tr key={member.user_id}>
              <th scope="row">{member.user_id}</th><td>{member.role}</td>
              <td><span className={`table-status table-status-${member.status === 'ACTIVE' ? 'approved' : 'revoked'}`}>
                {member.status === 'ACTIVE' ? 'Active' : 'Access removed'}
              </span></td>
              <td className="table-action">
              {member.can_manage && member.status === 'ACTIVE' && <>
                <button className="outline-button" disabled={pending} onClick={() => {
                  setAccount(member.user_id);
                  setRole(member.role === 'Document Manager' ? 'Document Manager' : 'End User');
                  document.getElementById('member-role')?.focus();
                }}>Change role</button>
              </>}
              {member.can_manage && member.status === 'ACTIVE' && (
                confirmation === member.user_id ? <div className="review-actions">
                  <select aria-label="Removal reason" className="workspace-select" value={removalReason} disabled={pending}
                    onChange={event => setRemovalReason(event.target.value)}>
                    <option value="">Select a reason</option><option value="OFFBOARDING">Offboarding</option>
                    <option value="ACCESS_REVIEW">Access review</option>
                  </select>
                  <button className="outline-button revoke-action" disabled={pending || !removalReason}
                    onClick={() => void changeMembership(member.user_id)}>Confirm removal</button>
                  <button className="outline-button" disabled={pending} onClick={() => setConfirmation(null)}>Cancel</button>
                </div> : <button className="outline-button" disabled={pending}
                  aria-label={`Remove access for ${member.user_id}`}
                  onClick={() => { setConfirmation(member.user_id); setRemovalReason(''); }}>Remove access</button>
              )}
              </td>
            </tr>)}
          </tbody></table></div>}
        </section>
        <div className="upload-card"><RoleHistory workspace={workspace} revision={revision} /></div>
      </>}
    </div>
  </main>;
}
