import { useEffect, useId, useState } from 'react';
import type { CSSProperties } from 'react';
import {
  Binary, Bot, Braces, CircleCheck, Database, FileCheck, FileText,
  Fingerprint, GitBranch, HardDrive, LockKeyhole, MessageSquare, Pause, Play,
  RotateCcw, ScanLine, Search, ShieldCheck, UserRound, Workflow,
} from 'lucide-react';

type Node = { label: string; icon: typeof FileText; x: number; y: number };
type Link = readonly [from: number, to: number, data: string, label: string];
type Scene = {
  title: string;
  detail: string;
  payload: string;
  flow: Link[];
  focus?: number[];
  problem?: boolean;
};

const node = (label: string, icon: typeof FileText, x: number, y: number): Node => ({ label, icon, x, y });

const ragNodes = [
  node('End User', UserRound, 12.5, 25), node('ChainRAG', Workflow, 37.5, 25),
  node('Qdrant', Search, 62.5, 25), node('Ollama', Bot, 87.5, 25),
  node('Query evidence', Braces, 12.5, 75), node('Fabric ledger', Database, 37.5, 75),
  node('Merkle checker', Fingerprint, 62.5, 75), node('Cited answer', MessageSquare, 87.5, 75),
];

const documentNodes = [
  node('Document Manager', UserRound, 12.5, 25), node('ChainRAG backend', Workflow, 37.5, 25),
  node('RAG preparation', ScanLine, 62.5, 25), node('IPFS storage', HardDrive, 87.5, 25),
  node('Workspace Manager', UserRound, 12.5, 75), node('Fabric registry', Database, 37.5, 75),
  node('Qdrant index', Binary, 62.5, 75), node('Auditor', ShieldCheck, 87.5, 75),
];

const merkleNodes = [
  node('Chunk 1', FileText, 12.5, 15), node('Chunk 2', FileText, 37.5, 15),
  node('Chunk 3', FileText, 62.5, 15), node('Chunk 4', FileText, 87.5, 15),
  node('Parent A', GitBranch, 25, 50), node('Parent B', GitBranch, 75, 50),
  node('Merkle root', Fingerprint, 50, 85),
];

const reportNodes = [
  node('Signed report', FileText, 12.5, 25), node('Report JSON', Braces, 37.5, 25),
  node('Ed25519 checker', LockKeyhole, 62.5, 25), node('Signature result', FileCheck, 87.5, 25),
  node('Reference anchor', Database, 12.5, 75), node('SHA-256 checker', Fingerprint, 37.5, 75),
  node('Hash comparison', Search, 62.5, 75), node('Audit result', ShieldCheck, 87.5, 75),
];

const lessons: { nodes: Node[]; scenes: Scene[] }[] = [
  { nodes: ragNodes, scenes: [
    { title: 'Receive the question', payload: 'How many days of paid leave?', detail: 'The End User sends a question in the HR Training workspace.', flow: [[0, 1, 'Question text and selected workspace', 'Question + workspace']] },
    { title: 'Check workspace access', payload: 'Workspace membership', detail: 'ChainRAG checks the End User permission in Fabric before using workspace sources.', flow: [[1, 5, 'Workspace ID, account ID and requested End User permission', 'Access request']] },
    { title: 'Find candidate chunks', payload: 'Vector search → Chunk 1', detail: 'ChainRAG searches Qdrant for relevant text in the selected workspace.', flow: [[1, 2, 'Question embedding and workspace filter', 'Search vector'], [2, 1, 'Candidate chunk text, document version and Merkle proof', 'Candidate chunks']] },
    { title: 'Load the approved manifest', payload: 'Status · version · registered root', detail: 'Fabric supplies the approved version and its Merkle root for comparison.', flow: [[1, 5, 'Document ID and requested version', 'Version lookup'], [5, 6, 'Approved status, registered root and chunk count', 'Status + Merkle root']] },
    { title: 'Verify the retrieved chunk', payload: 'Chunk 1 + proof siblings', detail: 'The checker reconstructs the root from the retrieved chunk and its proof. A match authorizes the chunk for generation.', flow: [[2, 6, 'Retrieved chunk text, index and proof siblings', 'Chunk + proof']], focus: [5] },
    { title: 'Generate with verified context', payload: 'Verified Chunk 1', detail: 'Ollama receives the verified context. The answer cites the chunk as [S1].', flow: [[6, 3, 'Question and verified context chunks', 'Question + context'], [3, 7, 'Generated answer and the [S1] citation', 'Answer + citation']] },
    { title: 'Return the answer', payload: '25 days of paid leave [S1]', detail: 'The user can open the citation to identify the source version and exact excerpt.', flow: [[7, 1, 'Generated answer and cited source labels', 'Answer + source labels'], [1, 0, 'Answer text, source references and Query ID', 'Answer + Query ID']] },
    { title: 'Anchor the query evidence', payload: 'SHA-256 of the query log', detail: 'The application queues an automatic Fabric anchor for the answered query. The digest can be compared during an audit.', flow: [[4, 5, 'Query ID, workspace ID and SHA-256 of the evidence log', 'Audit log hash']], focus: [7] },
  ] },
  { nodes: merkleNodes, scenes: [
    { title: 'Create four leaf hashes', payload: 'Document ID · version · index · text', detail: 'Each leaf commits to its place in version 1 and the exact text of its chunk.', flow: [], focus: [0, 1, 2, 3] },
    { title: 'Hash sibling pairs', payload: 'Two parent hashes', detail: 'Chunks 1 and 2 form one parent. Chunks 3 and 4 form the other.', flow: [[0, 4, 'Chunk 1 leaf hash', 'Leaf hash 1'], [1, 4, 'Chunk 2 leaf hash', 'Leaf hash 2'], [2, 5, 'Chunk 3 leaf hash', 'Leaf hash 3'], [3, 5, 'Chunk 4 leaf hash', 'Leaf hash 4']] },
    { title: 'Compute the reference root', payload: 'Tree digest + chunk count', detail: 'ChainRAG commits the combined digest and the number of chunks in the registered root.', flow: [[4, 6, 'Parent A hash', 'Parent hash A'], [5, 6, 'Parent B hash', 'Parent hash B']] },
    { title: 'Prove that Chunk 1 belongs', payload: '25 days · Root matches', detail: 'Chunk 2 and Parent B supply the proof siblings. The checker reconstructs the original root.', flow: [[0, 4, 'Chunk 1 leaf hash', 'Leaf hash 1'], [1, 4, 'Chunk 2 sibling hash', 'Sibling hash 2'], [4, 6, 'Reconstructed Parent A', 'Computed parent'], [5, 6, 'Parent B sibling hash', 'Sibling parent B']] },
    { title: 'Detect a changed chunk', payload: '50 days · Root mismatch', detail: 'Changing Chunk 1 changes its leaf, Parent A and the final root. The unchanged proof siblings cannot make the altered text pass.', flow: [[0, 4, 'Altered Chunk 1 leaf hash', 'Altered leaf hash'], [4, 6, 'Changed Parent A hash', 'Changed parent']], problem: true },
  ] },
  { nodes: documentNodes, scenes: [
    { title: 'Upload a new document', payload: 'leave_policy.txt · Version 1', detail: 'The Document Manager submits the file. The backend checks the workspace role before accepting the upload.', flow: [[0, 1, 'Original file bytes, filename and workspace ID', 'File + workspace']] },
    { title: 'Prepare the document for RAG', payload: 'Scan verdict · 4 chunks · Merkle root', detail: 'The preparation pipeline scans and extracts the document, splits it into chunks and computes the file hash and Merkle manifest.', flow: [[1, 2, 'File bytes and target document version', 'File + version'], [2, 1, 'Scan result, chunk manifest, SHA-256 and Merkle root', 'Scan + manifest']] },
    { title: 'Store and check the file', payload: 'IPFS CID + matching SHA-256', detail: 'ChainRAG stores the original file in IPFS, reads it back and confirms that its hash matches the received file.', flow: [[1, 3, 'Original file bytes', 'File bytes'], [3, 1, 'IPFS CID and downloaded bytes for SHA-256 comparison', 'CID + file bytes']] },
    { title: 'Register the version', payload: 'CID · SHA-256 · Merkle root · Pending', detail: 'The backend registers the prepared manifest in Fabric. The version is now visible in the review queue.', flow: [[1, 5, 'Document ID, version, CID, SHA-256, Merkle root and chunk count', 'Manifest + CID']], focus: [2, 3] },
    { title: 'Review the pending version', payload: 'Independent approval', detail: 'The Workspace Manager reviews the pending version. The reviewer must differ from the author.', flow: [[4, 1, 'Decision and reviewer comment', 'Review decision'], [5, 4, 'Pending version, author and registered manifest via the application', 'Pending manifest']] },
    { title: 'Rebuild and compare the manifest', payload: 'Original bytes + registered manifest', detail: 'The backend rereads IPFS, prepares the chunks again and checks the file hash, Merkle root and chunk count against Fabric.', flow: [[3, 1, 'Original bytes retrieved by CID', 'Original file'], [5, 1, 'Registered hash, root and chunk count', 'Registered manifest'], [1, 2, 'Original bytes and recorded version for reprocessing', 'File to reprocess']] },
    { title: 'Index verified chunks', payload: 'Embeddings · chunks · proofs', detail: 'The RAG indexer writes the reviewed chunks to Qdrant and the backend checks the stored chunks against the Fabric manifest.', flow: [[2, 6, 'Embeddings, chunk IDs, text and proofs', 'Chunks + proofs'], [5, 6, 'Registered root and version used to check indexed chunks via the backend', 'Reference root']] },
    { title: 'Activate after indexing', payload: 'Approved · Eligible for chat', detail: 'Once Qdrant confirms the indexed chunks, Fabric records the approval. Chat checks this status before using the version.', flow: [[6, 1, 'Retrieved indexed chunks for verification', 'Indexed chunks'], [1, 5, 'Approved status, reviewer identity and comment', 'Approval record']] },
    { title: 'Revoke and check again', payload: 'Revoked · Source excluded', detail: 'The manager revokes the version. Even if Qdrant still finds a chunk, the Fabric status prevents its use in a new answer.', flow: [[4, 5, 'Revocation decision and reason via the application', 'Revocation reason'], [5, 1, 'Revoked status used by the chat filter', 'Revoked status']], focus: [6], problem: true },
    { title: 'Review the audit evidence', payload: 'Version history + recorded hashes', detail: 'The auditor can verify the registered file and manifest and consult the recorded decisions and query evidence.', flow: [[7, 5, 'Audit lookup by document version', 'Audit lookup'], [5, 7, 'Registered manifest and decision history via the application', 'Ledger evidence']], focus: [3] },
  ] },
  { nodes: reportNodes, scenes: [
    { title: 'Open the signed report', payload: 'Original outcome · Finding', detail: 'The demonstration loads the sample report and its original signature.', flow: [[0, 1, 'Sample JSON payload and Ed25519 signature', 'JSON + signature']] },
    { title: 'Verify the signature', payload: 'Payload + public verification key', detail: 'The Ed25519 checker verifies that the signature matches the report payload.', flow: [[1, 2, 'Payload, signature and public verification key', 'Payload + public key'], [2, 3, 'Signature valid', 'Valid signature']] },
    { title: 'Compare the anchored hash', payload: 'Computed SHA-256 = reference SHA-256', detail: 'The hash of the original payload matches the local reference representing the Fabric anchor.', flow: [[1, 5, 'Original JSON bytes', 'Original JSON'], [4, 5, 'Reference SHA-256 represented by the sample anchor', 'Reference hash'], [5, 6, 'Computed hash and reference hash', 'Hashes to compare'], [6, 7, 'Hash match', 'Hash match']] },
    { title: 'Change the finding', payload: 'Finding → Passed', detail: 'The simulated edit changes the report payload while preserving the original signature and reference hash.', flow: [[0, 1, 'Modified result with the original signature', 'Modified JSON']], problem: true },
    { title: 'Detect the modification', payload: 'Invalid signature · Hash mismatch', detail: 'The modified report fails signature verification and its hash differs from the original reference.', flow: [[1, 2, 'Modified payload and original signature', 'Modified payload'], [2, 3, 'Invalid signature', 'Invalid signature'], [1, 5, 'Modified JSON bytes', 'Modified bytes'], [5, 6, 'Changed SHA-256 for comparison', 'Changed hash'], [6, 7, 'Hash mismatch', 'Hash mismatch']], problem: true },
  ] },
];

const point = ({ x, y }: Node) => ({ x: x * 8, y: y * 3 });
function connector(source: Node, destination: Node) {
  const start = point(source);
  const end = point(destination);
  const bend = Math.abs(start.y - end.y) < 1 ? (start.x < end.x ? -23 : 23) : 0;
  return `M ${start.x} ${start.y} Q ${(start.x + end.x) / 2} ${(start.y + end.y) / 2 + bend} ${end.x} ${end.y}`;
}

export function SimulationPlayer({ lesson }: { lesson: number }) {
  const { nodes, scenes } = lessons[lesson];
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selectedLink, setSelectedLink] = useState(0);
  const complete = index === scenes.length - 1;
  const scene = scenes[index];
  const markerId = useId();
  const active = new Set([...(scene.focus ?? []), ...scene.flow.flatMap(([from, to]) => [from, to])]);
  const links = new Map<string, Link>();
  for (const item of scenes) {
    for (const [from, to] of item.flow) links.set([from, to].sort().join('-'), [from, to, '', '']);
  }

  useEffect(() => {
    if (!playing || complete) return;
    const timer = window.setTimeout(() => {
      setIndex(index + 1);
      setSelectedLink(0);
      if (index + 1 === scenes.length - 1) setPlaying(false);
    }, 4600);
    return () => window.clearTimeout(timer);
  }, [playing, complete, index, scenes.length]);

  return <section className="simulation-player" aria-label="Animated walkthrough">
    <div className="simulation-stage">
      <header className="simulation-scene-header">
        <h4>{scene.title}</h4>
        <span className={scene.problem ? 'demo-failure' : ''}>{scene.problem ? <LockKeyhole size={15} /> : <CircleCheck size={15} />}{scene.payload}</span>
      </header>
      <div className={`simulation-network ${scene.problem ? 'simulation-problem' : ''}`} aria-label="Component flow">
        <svg key={index + '-' + playing} className="simulation-connections" viewBox="0 0 800 300" preserveAspectRatio="none" aria-hidden="true">
          <defs><marker id={markerId} viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="currentColor" /></marker></defs>
          {[...links].map(([key, [from, to]]) => <path key={key} className="simulation-link" d={connector(nodes[from], nodes[to])} />)}
          {scene.flow.map(([from, to], order) => {
            const path = connector(nodes[from], nodes[to]);
            const a = point(nodes[from]);
            const b = point(nodes[to]);
            const bend = Math.abs(a.y - b.y) < 1 ? (a.x < b.x ? -23 : 23) : 0;
            const middle = `M ${a.x} ${a.y} Q ${(3 * a.x + b.x) / 4} ${(3 * a.y + b.y) / 4 + bend / 2} ${(a.x + b.x) / 2} ${(a.y + b.y) / 2 + bend / 2}`;
            return <g key={`${index}-${from}-${to}`}>
              <path className={order === selectedLink ? 'simulation-live-link simulation-selected-link' : 'simulation-live-link'} d={path} />
              <path className="simulation-link-hit" d={path} onClick={() => { setPlaying(false); setSelectedLink(order); }} />
              <path className="simulation-arrow" d={middle} markerEnd={`url(#${markerId})`} />
              {playing && <circle className="simulation-packet" r="5">
                <animateMotion path={path} begin={`${order * .15}s`} dur={`${2.2 + order * .12}s`} repeatCount="indefinite" />
              </circle>}
            </g>;
          })}
        </svg>
        {scene.flow.map(([from, to, data, label]) => {
          const start = nodes[from];
          const end = nodes[to];
          const horizontal = start.y === end.y;
          const x = (start.x + end.x) / 2 + (start.x === end.x ? 5 : 0);
          const y = (start.y + end.y) / 2 + (horizontal ? (start.x < end.x ? -8 : 8) : 0);
          return <span key={from + '-' + to} className="simulation-link-label" title={data}
            style={{ left: x + '%', top: y + '%' }}>{label}</span>;
        })}
        {nodes.map(({ label, icon: Icon, x, y }, position) =>
          <div key={label} className={`simulation-node ${active.has(position) ? 'simulation-node-active' : ''}`}
            style={{ '--node-x': `${x}%`, '--node-y': `${y}%` } as CSSProperties}>
            <Icon size={23} aria-hidden="true" /><span>{label}</span>
          </div>)}
      </div>
      <p className="simulation-caption" aria-live="polite">{scene.detail}</p>
      {scene.flow.length > 0 && <div className="simulation-exchanges">
        <h5>Data exchanged</h5>
        <div className="simulation-exchange-options" role="group" aria-label="Exchanges in this scene">
          {scene.flow.map(([from, to], order) => <button key={order} type="button" className="outline-button"
            aria-pressed={order === selectedLink} onClick={() => { setPlaying(false); setSelectedLink(order); }}>
            {nodes[from].label} → {nodes[to].label}
          </button>)}
        </div>
        <p aria-live="polite">{scene.flow[selectedLink]?.[2]}</p>
      </div>}
    </div>
    <div className="simulation-controls">
      <button type="button" className="outline-button" onClick={() => {
        if (complete) { setIndex(0); setSelectedLink(0); }
        setPlaying(!playing);
      }}>{playing ? <Pause size={16} /> : complete ? <RotateCcw size={16} /> : <Play size={16} />}
        {playing ? 'Pause' : complete ? 'Replay' : 'Play'}
      </button>
      <label>Scene <input type="range" min={1} max={scenes.length} value={index + 1}
        aria-valuetext={(index + 1) + ' of ' + scenes.length + ': ' + scene.title}
        onChange={event => { setPlaying(false); setIndex(Number(event.target.value) - 1); setSelectedLink(0); }} /></label>
      <span>{index + 1} of {scenes.length}</span>
    </div>
    <ol className="simulation-chapters" aria-label="Jump to a scene">{scenes.map((item, position) => <li key={item.title}>
      <button type="button" className="outline-button" aria-current={position === index ? 'step' : undefined}
        onClick={() => { setPlaying(false); setIndex(position); setSelectedLink(0); }}>{item.title}</button>
    </li>)}</ol>
  </section>;
}
