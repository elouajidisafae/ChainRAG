import { useEffect, useState } from 'react';
import { WorkspaceDialog } from './WorkspaceDialog';

export const roleReasons = {
  ONBOARDING: 'Onboarding',
  RESPONSIBILITY_CHANGE: 'Responsibility change',
  ACCESS_REVIEW: 'Access review',
  OFFBOARDING: 'Offboarding',
  AUDIT_MANDATE: 'Audit mandate',
};

export type RoleChange = {
  user_id: string; actor_id: string; previous_role: string; new_role: string;
  reason: string; tx_id: string; recorded_at: string; signer_sha256: string;
};

const date = (row: RoleChange) => new Date(row.recorded_at).toLocaleString('en-GB');
const reason = (row: RoleChange) => roleReasons[row.reason as keyof typeof roleReasons] ?? 'Legacy operation';

export function RoleTransactionDialog({ selected, onClose }: { selected: RoleChange; onClose: () => void }) {
  return <WorkspaceDialog label="Role change transaction" busy={false} onClose={onClose}>
      <header className="version-heading"><div><h3>Role change transaction</h3><p className="source-meta">{selected.user_id}</p></div>
        <button className="outline-button" onClick={onClose}>Close</button></header>
      <dl className="governance-facts">
        <div><dt>Date</dt><dd>{date(selected)}</dd></div>
        <div><dt>Application actor</dt><dd>{selected.actor_id || 'Unavailable'}</dd></div>
        <div><dt>Previous role</dt><dd>{selected.previous_role || 'None'}</dd></div>
        <div><dt>New role</dt><dd><span className={`table-status table-status-${selected.new_role ? 'approved' : 'revoked'}`}>
          {selected.new_role || 'Removed'}</span></dd></div>
        <div><dt>Reason</dt><dd>{reason(selected)}</dd></div>
      </dl>
      <dl className="governance-proofs">
        <div><dt>Transaction ID</dt><dd><code>{selected.tx_id}</code></dd></div>
        <div><dt>Signer fingerprint</dt><dd><code>{selected.signer_sha256}</code></dd></div>
      </dl>
    </WorkspaceDialog>;
}

export function RoleHistory({ workspace, revision, role }: { workspace: string; revision: number; role?: string }) {
  const [rows, setRows] = useState<RoleChange[]>();
  const [error, setError] = useState(false);
  const [selected, setSelected] = useState<RoleChange>();

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/workspaces/${encodeURIComponent(workspace)}/role-history`, { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error('Role history unavailable');
        return response.json();
      }).then(result => {
        if (!controller.signal.aborted) { setRows(result); setError(false); }
      }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [workspace, revision]);

  const changes = role ? rows?.filter(row => row.previous_role === role || row.new_role === role) : rows;

  return <section aria-label="Role history" className="role-history">
    <h3>Role history</h3>
    {error ? <p className="error" role="alert">Could not read role history from Fabric.</p>
      : !changes ? <p role="status">Loading role history…</p>
      : changes.length === 0 ? <p className="source-meta">No role changes recorded since tracking was enabled.</p>
      : <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr><th scope="col">Date</th><th scope="col">Account</th><th scope="col">Previous role</th>
          <th scope="col">New role</th><th scope="col">Reason</th><th scope="col">Application actor</th><th scope="col">Fabric evidence</th></tr></thead>
        <tbody>{changes.map(row => <tr key={`${row.tx_id}:${row.user_id}`}>
          <td>{date(row)}</td><th scope="row">{row.user_id}</th>
          <td>{row.previous_role || 'None'}</td>
          <td><span className={`table-status table-status-${row.new_role ? 'approved' : 'revoked'}`}>
            {row.new_role || 'Removed'}</span></td>
          <td>{reason(row)}</td>
          <td>{row.actor_id || 'Unavailable'}</td>
          <td><button className="outline-button" onClick={() => setSelected(row)}>Transaction details</button></td>
        </tr>)}</tbody>
      </table></div>}
    {selected && <RoleTransactionDialog selected={selected} onClose={() => setSelected(undefined)} />}
  </section>;
}
