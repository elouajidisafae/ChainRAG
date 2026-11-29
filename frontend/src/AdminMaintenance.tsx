import { useEffect, useState } from 'react';
import { Activity, LoaderCircle, RefreshCw } from 'lucide-react';

type Check = {
  service: string;
  status: 'operational' | 'unavailable' | 'not_ready' | 'not_checked';
  detail: string;
  checked_at: string;
};

const labels: Record<Check['status'], string> = {
  operational: 'Operational',
  unavailable: 'Unavailable',
  not_ready: 'Not ready',
  not_checked: 'Not checked',
};

export function AdminMaintenance() {
  const [checks, setChecks] = useState<Check[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    fetch('/api/admin/maintenance', { signal: controller.signal })
      .then((response) => {
        if (response.status === 401) throw new Error('Your session has expired. Reload the page to sign in again.');
        if (response.status === 403) throw new Error('System administrator access is required.');
        if (!response.ok) throw new Error('Could not load service checks. Verify that the backend and PostgreSQL are running.');
        return response.json();
      })
      .then((result: Check[]) => {
        if (!Array.isArray(result)) throw new Error('The backend returned invalid service checks.');
        if (!controller.signal.aborted) setChecks(result);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) { setError(failure.message); setChecks([]); }
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [refresh]);

  const timestamp = checks.reduce((latest, item) => item.checked_at > latest ? item.checked_at : latest, '');

  return <main className="main">
    <header className="topbar">
      <div className="topbar-title"><Activity size={18} /><h1>Maintenance</h1></div>
      <button className="outline-button" disabled={loading} onClick={() => setRefresh((value) => value + 1)}>
        {loading ? <LoaderCircle size={16} /> : <RefreshCw size={16} />} Refresh checks
      </button>
    </header>
    <div className="documents-content">
      <section className="upload-card document-list maintenance-card" aria-label="Service checks">
        <div className="upload-heading">
          <span className="source-icon"><Activity size={19} /></span>
          <div><h2>Service status</h2>
            {timestamp && <p>Last checked <time dateTime={timestamp}>{new Date(timestamp).toLocaleString('en-GB')}</time></p>}
          </div>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {loading && <p className="waiting" role="status"><LoaderCircle size={16} /> Checking services…</p>}
        {checks.length > 0 && <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th scope="col">Service</th><th scope="col">Status</th><th scope="col">Details</th></tr></thead>
          <tbody>{checks.map(check => <tr key={check.service}>
            <th scope="row">{check.service}</th>
            <td><span className={`service-status service-${check.status}`}>{labels[check.status]}</span></td>
            <td>{check.detail}</td>
          </tr>)}</tbody>
        </table></div>}
      </section>
    </div>
  </main>;
}
