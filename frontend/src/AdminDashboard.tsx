import { useEffect, useState } from 'react';
import { Activity, ArrowRight, Boxes, Fingerprint, GitBranch, LayoutDashboard, ShieldCheck } from 'lucide-react';
import * as report from './simulationReport';
import { SimulationPlayer } from './SimulationPlayer';
import { AdminActivityChart } from './AdminActivityChart';

const workshops = [
  { title: 'From Document to Answer', icon: Boxes },
  { title: 'Merkle Proof Explorer', icon: GitBranch },
  { title: 'Document Governance & Audit', icon: ShieldCheck },
  { title: 'Verify a Signed Report', icon: Fingerprint },
];

const chunks = [
  'Full-time employees receive 25 days of paid leave each year.',
  'Submit leave requests through the HR portal.',
  'Managers review leave requests before approval.',
  'Unused leave may be carried over subject to policy.',
];

const encoder = new TextEncoder();
const exampleQueryLog = JSON.stringify({
  query_id: 'SIM-QUERY-01', status: 'ANSWERED',
  cited_sources: [{ label: 'S1', doc_id: 'SIM-LEAVE', version: 1, chunk_index: 0 }],
});
function sha(data: Uint8Array<ArrayBuffer>) {
  return crypto.subtle.digest('SHA-256', data).then(buffer => new Uint8Array(buffer));
}

function hex(data: Uint8Array) {
  return Array.from(data, value => value.toString(16).padStart(2, '0')).join('');
}

function parent(left: Uint8Array, right: Uint8Array) {
  return sha(new Uint8Array([1, ...left, ...right]));
}

async function merkle(text: string, index: number, siblings?: Uint8Array[]) {
  const leaves = await Promise.all(chunks.map((chunk, position) => sha(new Uint8Array([
    0, ...encoder.encode(JSON.stringify(['chainrag-chunks-v1', 'SIM-LEAVE', '1', position, position === index ? text : chunk])),
  ]))));
  const siblingLeaf = siblings?.[0] ?? leaves[index ^ 1];
  const firstPair = index % 2 ? await parent(siblingLeaf, leaves[index]) : await parent(leaves[index], siblingLeaf);
  const otherPairStart = index < 2 ? 2 : 0;
  const otherPair = siblings?.[1] ?? await parent(leaves[otherPairStart], leaves[otherPairStart + 1]);
  const top = index < 2 ? await parent(firstPair, otherPair) : await parent(otherPair, firstPair);
  const root = await sha(new Uint8Array([2, 0, 0, 0, 0, 0, 0, 0, chunks.length, ...top]));
  return { root: hex(root), leaves: leaves.map(hex), pairs: index < 2 ? [hex(firstPair), hex(otherPair)] : [hex(otherPair), hex(firstPair)],
    siblings: [siblingLeaf, otherPair] };
}

function Steps({ governance = false }: { governance?: boolean }) {
  const [step, setStep] = useState(0);
  const [source, setSource] = useState(false);
  const [replay, setReplay] = useState(false);
  const [queryHash, setQueryHash] = useState('');
  useEffect(() => {
    if (governance && globalThis.crypto?.subtle) {
      void sha(encoder.encode(exampleQueryLog)).then(value => setQueryHash(hex(value))).catch(() => {});
    }
  }, [governance]);
  const rows = governance ? [
    ['Deposit', 'The Document Manager submits version 1. The document is pending review.'],
    ['Approve', 'The Workspace Manager approves version 1. Fabric records the decision.'],
    ['Cite', 'An answer cites the approved version as [S1].'],
    ['Revoke', 'The Workspace Manager revokes version 1. The decision is recorded in Fabric.'],
    ['Audit', 'The auditor compares the recorded query evidence with the Fabric anchor.'],
  ] : [
    ['Search', 'Qdrant retrieves the paid leave chunk for the question below.'],
    ['Check access', 'The example user has the End User role in HR Training.'],
    ['Check status', 'Fabric lists version 1 of leave_policy.txt as Approved.'],
    ['Verify proof', 'The chunk proof reconstructs the registered Merkle root.'],
    ['Generate', 'The model receives the verified chunk and cites it as [S1].'],
    ['Anchor', 'ChainRAG records a hash of the query evidence in Fabric.'],
  ];
  return <>
    {!governance && <p className="demo-question">How many days of paid leave do full-time employees receive?</p>}
    <ol className="demo-steps">{rows.map(([label], index) => <li key={label}>
      <button className="outline-button" aria-current={index === step ? 'step' : undefined} onClick={() => {
        setStep(index); setSource(false); setReplay(false);
      }}>{label}</button>
    </li>)}</ol>
    <div className="demo-panel" aria-live="polite">
      <h3>{rows[step][0]}</h3><p>{rows[step][1]}</p>
      {!governance && step >= 4 && <p>Full-time employees receive 25 days of paid leave.{' '}
        <button className="citation" aria-expanded={source} onClick={() => setSource(!source)}>[S1]</button></p>}
      {source && <p><strong>leave_policy.txt · Version 1 · Chunk 1</strong><br />{chunks[0]}</p>}
      {governance && step >= 3 && <button className="outline-button" onClick={() => setReplay(true)}>Replay after revocation</button>}
      {replay && <p className="demo-failure">Source excluded. The example model receives zero chunks.</p>}
      {governance && step === 4 && <details><summary>Example Fabric anchor</summary>
        <dl className="demo-digests">
          <div><dt>Query ID</dt><dd><code>SIM-QUERY-01</code></dd></div>
          <div><dt>Example evidence SHA-256</dt><dd><code>{queryHash || 'Hash unavailable in this browser'}</code></dd></div>
          <div><dt>Illustrative Fabric transaction ID</dt><dd><code>SIM-FABRIC-TX-01</code></dd></div>
          <div><dt>Sample query evidence</dt><dd><code>{exampleQueryLog}</code></dd></div>
        </dl>
      </details>}
    </div>
    <button className="outline-button" disabled={step === rows.length - 1} onClick={() => {
      setStep(step + 1); setSource(false); setReplay(false);
    }}>Next step <ArrowRight size={15} /></button>
  </>;
}

function MerkleExplorer() {
  const [index, setIndex] = useState(0);
  const [text, setText] = useState(chunks[0]);
  const [comparison, setComparison] = useState<{ reference: Awaited<ReturnType<typeof merkle>>; candidate: Awaited<ReturnType<typeof merkle>> }>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let cancelled = false;
    setComparison(undefined);
    setError(false);
    (async () => {
      const reference = await merkle(chunks[index], index);
      const candidate = await merkle(text, index, reference.siblings);
      if (!cancelled) setComparison({ reference, candidate });
    })().catch(() => { if (!cancelled) setError(true); });
    return () => { cancelled = true; };
  }, [index, text]);

  return <>
    <p>Select a chunk and edit its text. The proof reuses the sibling hashes from the original document.</p>
    <div className="demo-chunks">{chunks.map((chunk, position) => <button key={chunk} className="outline-button"
      aria-pressed={position === index} onClick={() => { setIndex(position); setText(chunk); }}>Chunk {position + 1}</button>)}</div>
    <label className="demo-editor">Chunk text<textarea value={text} onChange={event => setText(event.target.value)} /></label>
    <div className="demo-chunks">
      {index === 0 && <button className="outline-button" onClick={() => setText(chunks[0].replace('25 days', '50 days'))}>Change to 50 days</button>}
      <button className="outline-button" onClick={() => setText(chunks[index])}>Restore original text</button>
    </div>
    {error && <p role="alert">Cryptographic verification requires localhost or HTTPS.</p>}
    {comparison && <div aria-live="polite">
      <p className={comparison.reference.root === comparison.candidate.root ? 'demo-success' : 'demo-failure'}>
        {comparison.reference.root === comparison.candidate.root ? 'Merkle proof verified' : 'Merkle proof failed · Chunk excluded'}
      </p>
      <div className="demo-tree" aria-label="Merkle tree">{[
        [{ label: 'Reconstructed root', value: comparison.candidate.root, expected: comparison.reference.root }],
        ...[comparison.candidate.pairs, comparison.candidate.leaves].map((values, level) => values.map((value, position) => ({
          label: level === 0 ? 'Parent ' + (position + 1) : 'Chunk ' + (position + 1), value,
          expected: (level === 0 ? comparison.reference.pairs : comparison.reference.leaves)[position],
        }))),
      ].map((row, level) => <div className="demo-tree-row" key={level}>{row.map(node => <div className={node.value !== node.expected ? 'demo-changed' : ''} key={node.label}>
        <strong>{node.label}</strong><code title={node.value}>{node.value.slice(0, 12)}…</code>
      </div>)}</div>)}</div>
      <dl className="demo-digests">
        <div><dt>Reference root</dt><dd><code>{comparison.reference.root}</code></dd></div>
        {comparison.reference.siblings.map((sibling, position) => <div key={position}><dt>Proof sibling {position + 1}</dt><dd><code>{hex(sibling)}</code></dd></div>)}
      </dl>
    </div>}
  </>;
}

function decodeBase64(value: string) {
  return Uint8Array.from(atob(value), character => character.charCodeAt(0));
}

function VerifyReportSimulation() {
  const [altered, setAltered] = useState(false);
  const [result, setResult] = useState<{ signature: boolean; hash: boolean }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const payload = altered ? report.payload.replace('"result":"Finding"', '"result":"Passed"') : report.payload;

  async function verify() {
    setBusy(true);
    setError(false);
    setResult(undefined);
    try {
      const bytes = encoder.encode(payload);
      const key = await crypto.subtle.importKey('spki', decodeBase64(report.key), 'Ed25519', false, ['verify']);
      setResult({
        signature: await crypto.subtle.verify('Ed25519', key, decodeBase64(report.signature), bytes),
        hash: hex(await sha(bytes)) === report.digest,
      });
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return <>
    <p>Verify a sample report against its Ed25519 signature and the reference hash that represents its Fabric anchor.</p>
    <pre className="demo-json">{JSON.stringify(JSON.parse(payload), null, 2)}</pre>
    <div className="demo-chunks">
      <button className="outline-button" disabled={busy} onClick={() => { setAltered(!altered); setResult(undefined); setError(false); }}>
        {altered ? 'Restore original report' : 'Change Finding to Passed'}
      </button>
      <button className="outline-button" disabled={busy} onClick={() => void verify()}>Verify sample report</button>
    </div>
    {error && <p role="alert">Verification requires localhost or HTTPS and browser support for Ed25519.</p>}
    {result && <div role="status">
      <p className={result.signature ? 'demo-success' : 'demo-failure'}>Ed25519 signature {result.signature ? 'verified' : 'invalid'}</p>
      <p className={result.hash ? 'demo-success' : 'demo-failure'}>Report hash {result.hash ? 'matches' : 'differs from'} the simulated Fabric anchor</p>
    </div>}
  </>;
}

type Service = { service: string; status: string; checked_at: string };
type OverviewItem = { label: string; status: string; tone: 'good' | 'neutral' | 'attention' };
type Snapshot = { accounts?: OverviewItem[]; workspaces?: OverviewItem[]; services?: Service[] };

function OverviewChart({ title, items, loading }: { title: string; items?: OverviewItem[]; loading: boolean }) {
  const [selection, setSelection] = useState('');
  const [expanded, setExpanded] = useState(false);
  const groups = new Map<string, { count: number; tone: OverviewItem['tone'] }>();
  for (const item of items ?? []) {
    const count = (groups.get(item.status)?.count ?? 0) + 1;
    groups.set(item.status, { count, tone: item.tone });
  }
  const selectedStatus = groups.has(selection) ? selection : '';
  const filtered = items?.filter(item => !selectedStatus || item.status === selectedStatus) ?? [];
  return <section className="overview-chart" aria-label={title}>
    <h3>{title}</h3>
    {items === undefined ? <p>{loading ? 'Loading…' : 'Unavailable'}</p> : !items.length ? <p>No records</p> : <>
      <div className="overview-chart-bars" role="group" aria-label={title + ' filters'}>
        {[...groups].map(([status, { count, tone }]) => <button key={status} type="button" className="overview-bar"
          aria-pressed={selectedStatus === status} onClick={() => { setSelection(selectedStatus === status ? '' : status); setExpanded(false); }}>
          <span>{status}</span><strong>{count}</strong>
          <span className="overview-bar-track" aria-hidden="true">
            <span className={'overview-fill-' + tone} style={{ width: 100 * count / items.length + '%' }} />
          </span>
        </button>)}
      </div>
      <p className="overview-chart-count" role="status">{filtered.length} of {items.length} matching
        {selectedStatus && <> · <button type="button" className="outline-button" onClick={() => { setSelection(''); setExpanded(false); }}>Clear filter</button></>}
      </p>
      <ul className="overview-chart-list">{(expanded ? filtered : filtered.slice(0, 5)).map(item =>
        <li key={item.label}><strong>{item.label}</strong><span>{item.status}</span></li>)}</ul>
      {filtered.length > 5 && <button type="button" className="outline-button" onClick={() => setExpanded(!expanded)}>
        {expanded ? 'Show fewer' : 'Show all ' + filtered.length}
      </button>}
    </>}
  </section>;
}
const serviceNames: Record<string, string> = { operational: 'Operational', unavailable: 'Unavailable', not_ready: 'Not ready', not_checked: 'Not checked' };

export function AdminDashboard() {
  const [module, setModule] = useState(0);
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      const get = async (endpoint: string) => {
        const response = await fetch('/api/admin/' + endpoint, { signal: controller.signal });
        if (!response.ok) throw new Error(endpoint);
        return response.json();
      };
      const [users, directory, health] = await Promise.allSettled([get('users'), get('workspaces'), get('maintenance')]);
      if (controller.signal.aborted) return;
      const data: Snapshot = {};
      if (users.status === 'fulfilled' && Array.isArray(users.value)) {
        data.accounts = users.value.map((account: { user_id: string; is_active: boolean }) => ({
          label: account.user_id, status: account.is_active ? 'Active' : 'Disabled', tone: account.is_active ? 'good' : 'neutral',
        }));
      }
      if (directory.status === 'fulfilled' && Array.isArray(directory.value.workspaces)) {
        data.workspaces = directory.value.workspaces.map((workspace: { name: string; workspace_id: string; is_active: boolean }) => ({
          label: workspace.name + ' · ' + workspace.workspace_id, status: workspace.is_active ? 'Active' : 'Inactive',
          tone: workspace.is_active ? 'good' : 'neutral',
        }));
      }
      if (health.status === 'fulfilled' && Array.isArray(health.value)) data.services = health.value;
      setSnapshot(data);
    }
    void load();
    return () => controller.abort();
  }, [revision]);
  const metrics = [
    ['Active accounts', snapshot?.accounts?.filter(account => account.status === 'Active').length, snapshot?.accounts?.length],
    ['Workspaces', snapshot?.workspaces?.length, undefined],
    ['Services operational', snapshot?.services?.filter(service => service.status === 'operational').length, snapshot?.services?.length],
  ] as const;
  const timestamp = snapshot?.services?.reduce((latest, item) => item.checked_at > latest ? item.checked_at : latest, '');
  return <main className="main">
    <header className="topbar">
      <div className="topbar-title"><LayoutDashboard size={18} /><h1>System Overview</h1></div>
      <button className="outline-button" disabled={!snapshot} onClick={() => { setSnapshot(undefined); setRevision(revision + 1); }}>Refresh overview</button>
    </header>
    <div className="documents-content admin-dashboard">
      <section className="upload-card document-list">
        <h2><Activity size={19} /> System status</h2>
        <div className="demo-metrics">{metrics.map(([label, value, total]) => <div key={label}>
          <span>{label}</span><strong>{value === undefined ? (snapshot ? 'Unavailable' : 'Loading…') : value}{total !== undefined && ' of ' + total}</strong>
          {value !== undefined && total !== undefined && total > 0 && <meter min={0} max={total} value={value} aria-label={label} />}
        </div>)}</div>
        {timestamp && <p>Last service check <time dateTime={timestamp}>{new Date(timestamp).toLocaleString('en-GB')}</time></p>}
        <div className="overview-charts">
          <OverviewChart title="Service health" loading={!snapshot} items={snapshot?.services?.map(service => ({
            label: service.service, status: serviceNames[service.status] ?? service.status,
            tone: service.status === 'operational' ? 'good' : service.status === 'not_checked' ? 'neutral' : 'attention',
          }))} />
          <OverviewChart title="Account status" loading={!snapshot} items={snapshot?.accounts} />
          <OverviewChart title="Workspace status" loading={!snapshot} items={snapshot?.workspaces} />
        </div>
      </section>
      <AdminActivityChart revision={revision} />
      <section className="upload-card document-list demo-workshop">
        <h2>How ChainRAG Works</h2>
        <p className="demo-sample">Simulation · Sample data</p>
        <nav className="demo-modules" aria-label="Demonstrations">{workshops.map(({ title, icon: Icon }, index) =>
          <button className="outline-button" type="button" key={title} aria-pressed={module === index} onClick={() => setModule(index)}>
            <Icon size={19} /> {title}
          </button>)}</nav>
        <div className="demo-content">
          <h3>{workshops[module].title}</h3>
          <SimulationPlayer key={module} lesson={module} />
          {module === 0 && <Steps />}
          {module === 1 && <MerkleExplorer />}
          {module === 2 && <Steps governance />}
          {module === 3 && <VerifyReportSimulation />}
        </div>
      </section>
    </div>
  </main>;
}
