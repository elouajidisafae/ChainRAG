import { useEffect, useState } from 'react';

export const roleReasons = {
  ONBOARDING: 'Onboarding',
  RESPONSIBILITY_CHANGE: 'Responsibility change',
  ACCESS_REVIEW: 'Access review',
  OFFBOARDING: 'Offboarding',
  AUDIT_MANDATE: 'Audit mandate',
};

type RoleChange = {
  user_id: string; actor_id: string; previous_role: string; new_role: string;
  reason: string; tx_id: string; recorded_at: string; signer_sha256: string;
};

export function RoleHistory({ workspace, revision }: { workspace: string; revision: number }) {
  const [rows, setRows] = useState<RoleChange[]>();
  const [error, setError] = useState(false);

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

  return <section aria-label="Role history" className="role-history">
    <h3>Role history</h3>
    {error ? <p className="error" role="alert">Could not read role history from Fabric.</p>
      : !rows ? <p role="status">Loading role history…</p>
      : rows.length === 0 ? <p className="source-meta">No role changes recorded since tracking was enabled.</p>
      : <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr><th scope="col">Date</th><th scope="col">Account</th><th scope="col">Previous role</th>
          <th scope="col">New role</th><th scope="col">Reason</th><th scope="col">Application actor</th><th scope="col">Fabric evidence</th></tr></thead>
        <tbody>{rows.map(row => <tr key={`${row.tx_id}:${row.user_id}`}>
          <td>{new Date(row.recorded_at).toLocaleString('en-GB')}</td><th scope="row">{row.user_id}</th>
          <td>{row.previous_role || 'None'}</td><td>{row.new_role || 'Removed'}</td>
          <td>{roleReasons[row.reason as keyof typeof roleReasons] ?? 'Legacy operation'}</td>
          <td>{row.actor_id || 'Unavailable'}</td>
          <td><details><summary>Transaction details</summary><p>Transaction ID <code>{row.tx_id}</code></p>
            <p>Signer fingerprint <code>{row.signer_sha256}</code></p></details></td>
        </tr>)}</tbody>
      </table></div>}
  </section>;
}
