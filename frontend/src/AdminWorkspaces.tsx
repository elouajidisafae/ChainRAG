import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { CreateAccountDialog } from './CreateAccountDialog';
import { WorkspaceDialog } from './WorkspaceDialog';
import { AdminWorkspaceAccess } from './AdminWorkspaceAccess';
import { Layers3, LoaderCircle, Plus, UserPlus } from 'lucide-react';

type WorkspaceRecord = { workspace_id: string; name: string; owner_id: string; is_active: boolean };
type WorkspaceDirectory = { workspaces: WorkspaceRecord[]; accounts: string[] };

function adminError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'System administrator access is required.';
  if (status === 422) return 'Enter a workspace name and select an active Workspace Manager account.';
  return 'Could not complete the request. Check the backend and Fabric gateway.';
}

export function AdminWorkspaces({ onBusy, onCreated, managersOnly }: {
  managersOnly: boolean;
  onBusy: (busy: boolean) => void;
  onCreated: () => void;
}) {
  const [directory, setDirectory] = useState<WorkspaceDirectory | null>(null);
  const [name, setName] = useState('');
  const [owner, setOwner] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState(false);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('all');
  const [creatingManager, setCreatingManager] = useState(false);
  const [creating, setCreating] = useState(false);
  const [access, setAccess] = useState<WorkspaceRecord>();
  const [alerts, setAlerts] = useState<{ workspace_id: string; affected_versions: number; oldest_unresolved: string }[]>();

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/admin/workspaces', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(adminError(response.status));
        return response.json();
      })
      .then((result: WorkspaceDirectory) => {
        if (!Array.isArray(result.workspaces) || !Array.isArray(result.accounts)) throw new Error('The workspace directory is invalid.');
        if (!controller.signal.aborted) setDirectory(result);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    if (managersOnly) return;
    fetch('/api/admin/report-alerts', { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('Alert lookup failed.');
      return response.json();
    }).then(items => { if (!controller.signal.aborted) setAlerts(items); })
      .catch(() => { if (!controller.signal.aborted) setAlerts(undefined); });
    return () => controller.abort();
  }, [managersOnly]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || !owner || pending) return;
    setPending(true);
    onBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch('/api/admin/workspaces', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), owner_id: owner }),
      });
      if (!response.ok) throw new Error(adminError(response.status));
      const workspace: WorkspaceRecord = await response.json();
      setDirectory((previous) => previous && { ...previous, workspaces: [...previous.workspaces, workspace] });
      setNotice(`${workspace.name} was created. ${workspace.owner_id} is its Workspace Manager.`);
      setName('');
      setOwner('');
      setCreating(false);
      onCreated();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not create the workspace.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  const term = search.trim().toLowerCase();
  const workspaces = directory?.workspaces.filter(item => !managersOnly || (
    (status === 'all' || item.is_active === (status === 'active')) &&
    [item.name, item.owner_id, item.workspace_id].some(value => value.toLowerCase().includes(term))
  )) ?? [];

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Layers3 size={18} /><h1>{managersOnly ? "Manager access" : "Workspace administration"}</h1></div>
      {managersOnly && <button className="upload-submit admin-primary-action"
        onClick={() => { setNotice(''); setCreatingManager(true); }}><UserPlus size={16} /> Create manager account</button>}
      {!managersOnly && <button className="upload-submit admin-primary-action" disabled={!directory || pending}
        onClick={() => { setError(''); setCreating(true); }}><Plus size={16} /> Create workspace</button>}
    </header>
    <div className="documents-content">
      {!creating && error && <p className="error" role="alert">{error}</p>}
      {creatingManager && <CreateAccountDialog manager onBusy={onBusy} onClose={() => setCreatingManager(false)}
        onCreated={account => {
          setCreatingManager(false);
          setNotice(`Manager account ${account.user_id} created. Choose a workspace to assign it.`);
        }} />}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!directory && !error && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading workspaces…</p>}
      {directory && <>
        {!managersOnly && <dl className="upload-card workspace-metrics" aria-label="Workspace statistics">
          <div><dt>Total workspaces</dt><dd>{directory.workspaces.length}</dd></div>
          <div><dt>Active workspaces</dt><dd>{directory.workspaces.filter(item => item.is_active).length}</dd></div>
          <div><dt>Eligible managers</dt><dd>{directory.accounts.length}</dd></div>
        </dl>}
        {alerts && alerts.length > 0 && <section className="upload-card" aria-labelledby="escalated-alerts">
          <h2 id="escalated-alerts">Escalated report alerts</h2>
          <ul className="document-rows">{alerts.map(item => <li key={item.workspace_id} className="document-row">
            <strong>{directory.workspaces.find(space => space.workspace_id === item.workspace_id)?.name ?? item.workspace_id}</strong>
            <span>{item.affected_versions} affected versions</span>
            <span className="table-status table-status-pending">Pending since {new Date(item.oldest_unresolved).toLocaleDateString('en-GB')}</span>
          </li>)}</ul>
        </section>}
        {creating && <WorkspaceDialog label="Create a workspace" busy={pending} onClose={() => setCreating(false)}>
          <div className="version-heading"><h2>Create a workspace</h2>
            <button className="outline-button" disabled={pending} onClick={() => setCreating(false)}>Close</button></div>
          {error && <p className="error" role="alert">{error}</p>}
          <form className="upload-form review-form" onSubmit={create}>
            <label>Workspace name<input required maxLength={120} value={name} disabled={pending}
              onChange={(event) => setName(event.target.value)} /></label>
            <label>Workspace manager<select className="workspace-select" required value={owner} disabled={pending}
              onChange={(event) => setOwner(event.target.value)}>
              <option value="">Select a manager account</option>
              {directory.accounts.map((account) => <option key={account} value={account}>{account}</option>)}
            </select></label>
            {directory.accounts.length === 0 && <p>Go to Users → Manager access to create a manager account.</p>}
            <button className="upload-submit" disabled={pending || !owner || !name.trim()}>
              <Plus size={17} /> {pending ? 'Creating…' : 'Create workspace'}
            </button>
          </form>
        </WorkspaceDialog>}
        {managersOnly && <section className="upload-card" aria-label="Manager access filters">
          <div className="admin-filters">
            <label>Search<input placeholder="Account or workspace" value={search} onChange={event => setSearch(event.target.value)} /></label>
            <label>Workspace status<select className="workspace-select" value={status} onChange={event => setStatus(event.target.value)}>
              <option value="all">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
            </select></label>
          </div>
        </section>}
        <section className="upload-card document-list" aria-labelledby="workspace-directory">
          <h2 id="workspace-directory">{managersOnly ? "Workspace managers" : "Workspaces"}</h2>
          {workspaces.length === 0 ? <p className="list-empty">{managersOnly ? "No matching manager assignments." : "No workspaces have been created."}</p>
            : <div className="activity-table-wrap"><table className="activity-table workspace-table">
              <thead><tr><th scope="col">Workspace</th><th scope="col">Manager</th>
                <th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
              <tbody>{workspaces.map(workspace => <tr key={workspace.workspace_id}>
                <th scope="row"><strong>{workspace.name}</strong><p className="source-meta"><code>{workspace.workspace_id}</code></p></th>
                <td>{workspace.owner_id}</td>
                <td><span className={`table-status table-status-${workspace.is_active ? 'approved' : 'revoked'}`}>
                  {workspace.is_active ? 'Active' : 'Inactive'}</span></td>
                <td>{workspace.is_active && <button className="outline-button" onClick={() => setAccess(workspace)}>Manage manager</button>}</td>
              </tr>)}</tbody>
            </table></div>}
        </section>
      </>}
      {access && <AdminWorkspaceAccess workspace={access.workspace_id} name={access.name} onBusy={onBusy}
        onClose={() => setAccess(undefined)} onChanged={nextOwner => {
          setDirectory(previous => previous && { ...previous, workspaces: previous.workspaces.map(item =>
            item.workspace_id === access.workspace_id ? { ...item, owner_id: nextOwner } : item) });
          onCreated();
        }} />}
    </div>
  </main>;
}
