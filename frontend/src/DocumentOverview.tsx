import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { BarChart3, Plus } from 'lucide-react';
import { CorrectionRequests } from './CorrectionCase';
import { Documents } from './Documents';
import { statusLabels } from './DocumentList';
import type { DocumentVersion } from './DocumentList';
import { loadWorkspaceVersions, startOfWeek, VersionChart, WeeklyTrend } from './WorkspaceOverview';

const weekLabel = (week: string) => new Date(week).toLocaleDateString('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });

export function DocumentOverview({ workspace, workspaceName, workspaceControl, userId, onBusy }: {
  workspace: string; workspaceName: string; workspaceControl: ReactNode; userId: string | null;
  onBusy: (busy: boolean) => void;
}) {
  const [versions, setVersions] = useState<DocumentVersion[] | null>();
  const [revision, refresh] = useState(0);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [week, setWeek] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    void loadWorkspaceVersions('/api/workspaces/' + encodeURIComponent(workspace), signal)
      .then(result => { if (!signal.aborted) setVersions(result.filter(version => version.author_id === userId)); })
      .catch(() => { if (!signal.aborted) setVersions(null); });
    return () => controller.abort();
  }, [workspace, userId, revision]);

  const bars = ['PENDING', 'APPROVED', 'REJECTED', 'SUPERSEDED', 'REVOKED'].map(key => ({
    key, label: statusLabels[key], count: versions?.filter(version => version.status === key).length ?? 0,
  }));
  const weeks = Array.from({ length: 8 }, (_, index) => {
    const key = startOfWeek(Date.now() - (7 - index) * 7 * 86_400_000);
    return { key, label: 'Week of ' + weekLabel(key), count: versions?.filter(version => startOfWeek(version.created_at) === key).length ?? 0 };
  });
  const visible = versions?.filter(version => (!status || version.status === status) && (!week || startOfWeek(version.created_at) === week)) ?? [];

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><BarChart3 size={18} /><h1>Document Overview</h1></div>{workspaceControl}</header>
    <div className="documents-content admin-dashboard manager-overview">
      <section className="upload-card document-list" aria-label="My uploads">
        <div className="manager-section-heading"><h2>My uploads</h2>
          <button className="outline-button" disabled={uploadBusy} aria-expanded={uploadOpen} onClick={() => setUploadOpen(!uploadOpen)}>
            <Plus size={16} /> {uploadOpen ? 'Close upload' : 'New upload'}
          </button>
        </div>
        <p className="source-meta">Versions you submitted in {workspaceName}</p>
        {uploadOpen && <Documents workspace={workspace} workspaceName={workspaceName}
          onUploading={busy => { setUploadBusy(busy); onBusy(busy); }} onUploaded={() => refresh(value => value + 1)} />}
        {versions === null ? <p role="alert" className="error">Could not load upload statistics.</p>
          : versions === undefined ? <p role="status">Loading statistics…</p> : <>
            <div className="demo-metrics">
              <div><span>Distinct documents</span><strong>{new Set(versions.map(version => version.doc_id)).size}</strong></div>
              <div><span>Versions submitted</span><strong>{versions.length}</strong></div>
              <div><span>Pending review</span><strong>{bars[0].count}</strong></div>
              <div><span>Approved</span><strong>{bars[1].count}</strong></div>
            </div>
            <div className="document-overview-charts">
              <div><h3>Versions by status</h3><VersionChart bars={bars} selected={status} select={key => setStatus(status === key ? '' : key)} /></div>
              <div><h3>Uploads by week</h3><p className="source-meta">Last eight weeks · UTC</p>
                <WeeklyTrend bars={weeks} selected={week} unit="uploads" select={key => setWeek(week === key ? '' : key)} /></div>
            </div>
            <div className="manager-section-heading"><h3>{visible.length} matching versions</h3>
              {(status || week) && <button className="outline-button" onClick={() => { setStatus(''); setWeek(''); }}>Clear filters</button>}
            </div>
            {visible.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
              <thead><tr><th>Document</th><th>Version</th><th>Status</th><th>Submitted (UTC)</th></tr></thead>
              <tbody>{visible.map(version => <tr key={version.doc_id + ':' + version.version}>
                <td>{version.filename ?? version.doc_id}{version.filename && <small>{version.doc_id}</small>}</td>
                <td>{version.version}</td><td>{statusLabels[version.status]}</td><td>{weekLabel(version.created_at)}</td>
              </tr>)}</tbody>
            </table></div> : <p className="source-meta">No matching uploads.</p>}
          </>}
      </section>
      <CorrectionRequests workspace={workspace} onBusy={onBusy} chart />
    </div>
  </main>;
}
