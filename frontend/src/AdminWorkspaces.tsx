import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Layers3, LoaderCircle, Plus } from 'lucide-react';

type WorkspaceRecord = { workspace_id: string; name: string; owner_id: string; is_active: boolean };
type WorkspaceDirectory = { workspaces: WorkspaceRecord[]; accounts: string[] };

function adminError(status: number) {
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 403) return 'System administrator access is required.';
  if (status === 422) return 'Enter a workspace name and select an existing account.';
  return 'Could not complete the request. Check the backend and Fabric gateway.';
}

export function AdminWorkspaces({ onBusy, onCreated }: {
  onBusy: (busy: boolean) => void;
  onCreated: () => void;
}) {
  const [directory, setDirectory] = useState<WorkspaceDirectory | null>(null);
  const [name, setName] = useState('');
  const [owner, setOwner] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState(false);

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
      onCreated();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not create the workspace.');
    } finally {
      setPending(false);
      onBusy(false);
    }
  }

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><Layers3 size={18} /><h1>Workspace administration</h1></div></header>
    <div className="documents-content">
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="decision-notice" role="status">{notice}</p>}
      {!directory && !error && <p className="waiting" role="status"><LoaderCircle size={16} /> Loading workspaces…</p>}
      {directory && <>
        <dl className="upload-card workspace-metrics" aria-label="Workspace statistics">
          <div><dt>Total workspaces</dt><dd>{directory.workspaces.length}</dd></div>
          <div><dt>Active workspaces</dt><dd>{directory.workspaces.filter(item => item.is_active).length}</dd></div>
          <div><dt>Active accounts</dt><dd>{directory.accounts.length}</dd></div>
        </dl>
        <section className="upload-card" aria-labelledby="create-workspace">
          <h2 id="create-workspace">Create a workspace</h2>
          <form className="upload-form review-form" onSubmit={create}>
            <label>Workspace name<input required maxLength={120} value={name} disabled={pending}
              onChange={(event) => setName(event.target.value)} /></label>
            <label>Workspace manager<select className="workspace-select" required value={owner} disabled={pending}
              onChange={(event) => setOwner(event.target.value)}>
              <option value="">Select an account</option>
              {directory.accounts.map((account) => <option key={account} value={account}>{account}</option>)}
            </select></label>
            <button className="upload-submit" disabled={pending || !owner || !name.trim()}>
              <Plus size={17} /> {pending ? 'Creating…' : 'Create workspace'}
            </button>
          </form>
        </section>
        <section className="upload-card document-list" aria-labelledby="workspace-directory">
          <h2 id="workspace-directory">Workspaces</h2>
          {directory.workspaces.length === 0 ? <p className="list-empty">No workspaces have been created.</p>
            : <ul className="document-rows">
              {directory.workspaces.map((workspace) => <li className="document-row" key={workspace.workspace_id}>
                <div><strong>{workspace.name}</strong><p className="source-meta">{workspace.workspace_id}</p></div>
                <span>Manager: {workspace.owner_id}</span>
                <span className="document-status">{workspace.is_active ? 'Active' : 'Inactive'}</span>
              </li>)}
            </ul>}
        </section>
      </>}
    </div>
  </main>;
}
