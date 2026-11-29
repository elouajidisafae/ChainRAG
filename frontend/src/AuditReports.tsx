import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck } from 'lucide-react';
import { DocumentAudit } from './DocumentAudit';

const checks = {
  document_integrity: 'Document integrity',
  document_lifecycle: 'Document lifecycle',
  access_governance: 'Access governance',
  rag_traceability: 'RAG traceability',
  incident_follow_up: 'Incident follow-up',
};
type Check = keyof typeof checks;
const allChecks = Object.keys(checks) as Check[];
const scopes = { document: 'Document version', single: 'Single workspace', selected: 'Selected workspaces', all: 'All workspaces' };
type Scope = keyof typeof scopes;
type ReportStatus = 'Passed' | 'Finding' | 'Evidence unavailable' | 'Not applicable';
type Counts = Record<ReportStatus, number>;
const statuses: ReportStatus[] = ['Passed', 'Finding', 'Evidence unavailable', 'Not applicable'];
const colors = { Passed: 'approved', Finding: 'revoked', 'Evidence unavailable': 'pending', 'Not applicable': 'neutral' };
type Workspace = { workspace_id: string; name: string };
type Anchor = { report_id: string; cid: string; sha256: string; key_id: string; tx_id: string; recorded_at: string; workspace_ids: string[] };
type Envelope = {
  report: {
    report_id: string; auditor_id: string; scope: Scope; period: { start: string | null; end: string | null };
    summary: Counts;
    workspaces: (Workspace & { summary: Counts; findings: { check: Check; status: ReportStatus; item: string; detail: string; evidence: unknown }[] })[];
  };
  anchor: Anchor; signature: string; key_id: string;
};
type Tab = 'Run audit' | 'Audit reports' | 'Verify report' | 'Evidence tools';

async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/audit/reports${path}`, body === undefined ? undefined : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not complete the audit request.');
  return result as T;
}

function ReportDetails({ envelope }: { envelope: Envelope }) {
  const { report, anchor } = envelope;
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(envelope, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `chainrag-audit-${anchor.report_id}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="upload-card audit-full">
    <div className="version-heading"><h2>Signed audit report</h2>
      <button className="outline-button" onClick={download}>Download signed report</button>
    </div>
    <p className="decision-notice">Signature and Fabric anchor verified</p>
    <dl className="version-evidence audit-proof">
      <div><dt>Scope</dt><dd>{scopes[report.scope]}</dd></div>
      <div><dt>Auditor</dt><dd>{report.auditor_id}</dd></div>
      <div><dt>Period (UTC)</dt><dd>{report.period.start || 'Beginning'} to {report.period.end || 'Present'}</dd></div>
      <div><dt>Anchored</dt><dd>{new Date(anchor.recorded_at).toLocaleString('en-GB')}</dd></div>
      <div><dt>Report ID</dt><dd><code>{anchor.report_id}</code></dd></div>
      <div><dt>Fabric transaction ID</dt><dd><code>{anchor.tx_id}</code></dd></div>
      <div><dt>IPFS CID</dt><dd><code>{anchor.cid}</code></dd></div>
      <div><dt>Report SHA-256</dt><dd><code>{anchor.sha256}</code></dd></div>
      <div><dt>Signing key fingerprint</dt><dd><code>{anchor.key_id}</code></dd></div>
    </dl>
    <dl className="workspace-metrics audit-proof">{statuses.map(status => <div key={status}><dt>{status}</dt><dd>{report.summary[status]}</dd></div>)}</dl>
    {report.workspaces.length > 1 && <div className="activity-table-wrap">
      <table className="activity-table workspace-table">
        <thead><tr><th scope="col">Workspace</th>{statuses.map(status => <th key={status} scope="col">{status}</th>)}</tr></thead>
        <tbody>{report.workspaces.map(space => <tr key={space.workspace_id}><th scope="row">{space.name}</th>
          {statuses.map(status => <td key={status}>{space.summary[status]}</td>)}</tr>)}</tbody>
      </table>
    </div>}
    {report.workspaces.map(space => <details className="audit-workspace-detail" key={space.workspace_id} open={report.workspaces.length === 1}>
      <summary>{space.name} <span className="source-meta">{space.workspace_id}</span></summary>
      <div className="activity-table-wrap"><table className="activity-table workspace-table">
        <thead><tr><th scope="col">Check</th><th scope="col">Item</th><th scope="col">Result</th><th scope="col">Details</th></tr></thead>
        <tbody>{space.findings.map((finding, index) => <tr key={index}>
          <td>{checks[finding.check]}</td><th scope="row">{finding.item}</th>
          <td><span className={`table-status table-status-${colors[finding.status]}`}>{finding.status}</span></td>
          <td>{finding.detail}{finding.evidence != null && <details><summary>Evidence</summary>
            <pre className="audit-evidence-json">{JSON.stringify(finding.evidence, null, 2)}</pre></details>}</td>
        </tr>)}</tbody>
      </table></div>
    </details>)}
  </section>;
}

export function AuditReports({ workspaces, onBusy }: { workspaces: Workspace[]; onBusy: (busy: boolean) => void }) {
  const [tab, setTab] = useState<Tab>('Run audit');
  const [scope, setScope] = useState<Scope>('single');
  const [workspace, setWorkspace] = useState(workspaces.length === 1 ? workspaces[0].workspace_id : '');
  const [selectedWorkspaces, setSelectedWorkspaces] = useState<string[]>([]);
  const [selectedChecks, setSelectedChecks] = useState<Check[]>(allChecks.slice(0, 3));
  const [docId, setDocId] = useState('');
  const [filename, setFilename] = useState('');
  const [version, setVersion] = useState('1');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [file, setFile] = useState<File>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<Envelope>();
  const [archives, setArchives] = useState<Anchor[]>();
  const [attempt, setAttempt] = useState<{ input: string; id: string }>();
  const availableChecks = scope === 'document' ? allChecks.slice(0, 2) : allChecks;

  useEffect(() => {
    if (tab !== 'Audit reports') return;
    let current = true;
    api<Anchor[]>('').then(rows => { if (current) setArchives(rows); })
      .catch((problem: Error) => { if (current) setError(problem.message); });
    return () => { current = false; };
  }, [tab]);

  function switchTab(page: Tab) {
    setError('');
    setResult(undefined);
    setPending(false);
    setFile(undefined);
    setTab(page);
  }

  async function submit(run: () => Promise<Envelope>) {
    if (pending) return;
    setError('');
    setResult(undefined);
    setPending(true);
    onBusy(true);
    try {
      setResult(await run());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'The audit request failed.');
    } finally {
      onBusy(false);
      setPending(false);
    }
  }

  const workspaceIds = scope === 'all' ? [] : scope === 'selected'
    ? selectedWorkspaces.filter(id => workspaces.some(space => space.workspace_id === id))
    : workspaces.some(space => space.workspace_id === workspace) ? [workspace] : [];
  const chosenChecks = availableChecks.filter(check => selectedChecks.includes(check));
  const canRun = chosenChecks.length > 0 && (scope === 'all' ? workspaces.length > 0
    : scope === 'selected' ? workspaceIds.length >= 2 : workspaceIds.length === 1)
    && (scope !== 'document' || docId.trim().length > 0 && Number(version) > 0);

  function runAudit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canRun || pending) return;
    const input = {
      scope, workspace_ids: [...workspaceIds].sort(), checks: chosenChecks,
      start: scope === 'document' ? null : start || null, end: scope === 'document' ? null : end || null,
      document: scope === 'document' ? { doc_id: docId.trim(), version: Number(version), filename: filename.trim() || null } : null,
    };
    const encoded = JSON.stringify(input);
    const reportId = attempt?.input === encoded ? attempt.id : crypto.randomUUID();
    setAttempt({ input: encoded, id: reportId });
    void submit(async () => {
      const report = await api<Envelope>('', { ...input, report_id: reportId });
      setAttempt(undefined);
      return report;
    });
  }

  const workspacePicker = <label>Workspace<select className="workspace-select" required disabled={pending} value={workspace}
    onChange={event => setWorkspace(event.target.value)}>
    <option value="">Select a workspace</option>
    {workspaces.map(space => <option key={space.workspace_id} value={space.workspace_id}>{space.name}</option>)}
  </select></label>;

  return <main className="main">
    <header className="topbar"><div className="topbar-title"><ShieldCheck size={18} /><h1>Audit</h1></div>
      <nav className="audit-tabs" aria-label="Audit pages">
        {(['Run audit', 'Audit reports', 'Verify report', 'Evidence tools'] as const).map(page =>
          <button className="outline-button" key={page} disabled={pending}
            aria-current={page === tab ? 'page' : undefined} onClick={() => switchTab(page)}>{page}</button>)}
      </nav>
    </header>
    <div className="documents-content audit-report-content">
      {tab === 'Run audit' && <section className="upload-card audit-full">
        <h2>Run audit</h2>
        <form className="upload-form review-form" onSubmit={runAudit}>
          <fieldset className="audit-fields" disabled={pending}>
            <label>Audit scope<select className="workspace-select" value={scope} onChange={event => {
              const next = event.target.value as Scope;
              if (next === 'document' && !selectedChecks.some(check => allChecks.slice(0, 2).includes(check))) {
                setSelectedChecks(allChecks.slice(0, 2));
              }
              setScope(next);
            }}>{Object.entries(scopes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
            {(scope === 'document' || scope === 'single') && workspacePicker}
            {scope === 'selected' && <fieldset className="audit-options"><legend>Workspaces</legend>
              {workspaces.map(space => <label key={space.workspace_id}><input type="checkbox"
                checked={workspaceIds.includes(space.workspace_id)} onChange={event => setSelectedWorkspaces(previous =>
                  event.target.checked ? [...previous, space.workspace_id] : previous.filter(id => id !== space.workspace_id))} />
                {space.name}</label>)}
            </fieldset>}
            {scope === 'all' && <p role="status">{workspaces.length} accessible workspaces</p>}
            {scope === 'document' ? <div className="audit-fields-row">
              <label>Document ID<input required maxLength={128} value={docId} onChange={event => setDocId(event.target.value)} /></label>
              <label>Version<input required type="number" min={1} step={1} value={version} onChange={event => setVersion(event.target.value)} /></label>
              <label>Original filename (older uploads only)<input maxLength={255} value={filename} onChange={event => setFilename(event.target.value)} /></label>
            </div> : <div className="audit-fields-row">
              <label>Start date (UTC)<input type="date" value={start} max={end || undefined} onChange={event => setStart(event.target.value)} /></label>
              <label>End date (UTC)<input type="date" value={end} min={start || undefined} onChange={event => setEnd(event.target.value)} /></label>
            </div>}
            <fieldset className="audit-options"><legend>Checks</legend>
              <button type="button" className="outline-button" onClick={() => setSelectedChecks(availableChecks)}>Select all checks</button>
              {availableChecks.map(check => <label key={check}><input type="checkbox" checked={chosenChecks.includes(check)}
                onChange={event => setSelectedChecks(previous => event.target.checked ? [...previous, check] : previous.filter(item => item !== check))} />
                {checks[check]}</label>)}
            </fieldset>
            <button className="upload-submit" disabled={!canRun}>Run audit</button>
          </fieldset>
        </form>
      </section>}
      {tab === 'Audit reports' && <section className="upload-card audit-full">
        <h2>Audit reports</h2>
        {archives?.length ? <div className="activity-table-wrap"><table className="activity-table workspace-table">
          <thead><tr><th scope="col">Anchored</th><th scope="col">Report ID</th><th scope="col">Workspaces</th><th scope="col">Action</th></tr></thead>
          <tbody>{archives.map(anchor => <tr key={anchor.report_id}>
            <td>{new Date(anchor.recorded_at).toLocaleString('en-GB')}</td><th scope="row">{anchor.report_id}</th>
            <td>{anchor.workspace_ids.map(id => workspaces.find(space => space.workspace_id === id)?.name ?? id).join(', ')}</td>
            <td><button className="outline-button" disabled={pending}
              onClick={() => void submit(() => api<Envelope>(`/${anchor.report_id}`))}>Open report</button></td>
          </tr>)}</tbody>
        </table></div> : <p>{archives ? 'No audit reports found.' : error ? 'Report list unavailable.' : 'Loading reports…'}</p>}
      </section>}
      {tab === 'Verify report' && <section className="upload-card audit-full">
        <h2>Verify report</h2>
        <form className="upload-form review-form" onSubmit={event => {
          event.preventDefault();
          if (file) void submit(async () => api<Envelope>('/verify', JSON.parse(await file.text())));
        }}>
          <label>Signed audit report JSON<input type="file" accept=".json,application/json" disabled={pending}
            onChange={event => setFile(event.target.files?.[0])} /></label>
          <button className="upload-submit" disabled={!file || pending}>Verify report</button>
        </form>
      </section>}
      {tab === 'Evidence tools' && <section className="upload-card audit-full">
        <div className="upload-form">{workspacePicker}</div>
        {workspaces.some(space => space.workspace_id === workspace)
          ? <DocumentAudit workspace={workspace} key={workspace} onBusy={busy => { setPending(busy); onBusy(busy); }} embedded />
          : null}
      </section>}
      {error && <p className="error audit-full" role="alert">{error}</p>}
      {pending && tab !== 'Evidence tools' && <p className="waiting audit-full" role="status">
        {tab === 'Run audit' ? 'Checking evidence, signing and anchoring the report…' : 'Verifying the report…'}
      </p>}
      {result && <ReportDetails envelope={result} />}
    </div>
  </main>;
}
