import { useEffect, useState } from 'react';
import { ArrowRight, Database, FileCheck, FileText, GitBranch, LockKeyhole, MessageSquare, Pause, Play, RotateCcw, Search, ShieldCheck } from 'lucide-react';

const lessons = [
  [
    [Search, 'Find a relevant chunk', 'Question about paid leave', 'Qdrant retrieves Chunk 1'],
    [LockKeyhole, 'Check access and status', 'End User · HR Training', 'Version 1 is approved'],
    [GitBranch, 'Verify the chunk', 'Chunk 1 + Merkle proof', 'Registered root matches'],
    [MessageSquare, 'Generate the answer', 'Verified chunk', '25 days of paid leave [S1]'],
    [Database, 'Anchor the query log', 'Query evidence hash', 'Example Fabric anchor'],
  ],
  [
    [FileText, 'Split into four chunks', 'leave_policy.txt', 'Chunks 1, 2, 3 and 4'],
    [GitBranch, 'Build the tree', 'Four leaf hashes', 'Two parents → one Merkle root'],
    [ShieldCheck, 'Check the original text', '25 days + original proof siblings', 'Reference root matches'],
    [GitBranch, 'Alter the text', '50 days + same proof siblings', 'Root differs · Chunk excluded'],
  ],
  [
    [FileText, 'Submit the document', 'Document Manager uploads V1', 'Pending review'],
    [FileCheck, 'Approve the version', 'Workspace Manager approves V1', 'Approved · Available to chat'],
    [LockKeyhole, 'Revoke and replay', 'V1 is revoked in Fabric', 'Source excluded from the answer'],
    [Database, 'Verify the earlier trace', 'Auditor reads the query evidence', 'Earlier Fabric anchor still matches'],
  ],
  [
    [FileText, 'Open a signed report', 'Original result · Finding', 'Read the payload and signature'],
    [ShieldCheck, 'Verify the original', 'Ed25519 public key + report hash', 'Signature and reference hash match'],
    [FileText, 'Change the report result', 'Finding → Passed', 'Original signature retained'],
    [LockKeyhole, 'Verify the modified copy', 'Changed payload + original signature', 'Verification fails'],
  ],
] as const;

export function SimulationPlayer({ lesson }: { lesson: number }) {
  const scenes = lessons[lesson];
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const complete = index === scenes.length - 1;
  const [Icon, title, input, output] = scenes[index];

  useEffect(() => {
    if (!playing || complete) return;
    const timer = window.setTimeout(() => {
      setIndex(index + 1);
      if (index + 1 === scenes.length - 1) setPlaying(false);
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [playing, complete, index, scenes.length]);

  return <section className="simulation-player" aria-label="Animated walkthrough">
    <div className="simulation-stage" key={index}>
      <h4>{title}</h4>
      <div className="simulation-flow">
        <div><FileText size={23} /><span>{input}</span></div>
        <span className="simulation-transition"><ArrowRight size={22} /></span>
        <div><Icon size={25} /><span>{output}</span></div>
      </div>
    </div>
    <div className="simulation-controls">
      <button type="button" className="outline-button" onClick={() => {
        if (complete) setIndex(0);
        setPlaying(!playing);
      }}>{playing ? <Pause size={16} /> : complete ? <RotateCcw size={16} /> : <Play size={16} />}
        {playing ? 'Pause' : complete ? 'Replay' : 'Play'}
      </button>
      <label>Scene <input type="range" min={1} max={scenes.length} value={index + 1}
        aria-valuetext={(index + 1) + ' of ' + scenes.length + ': ' + title}
        onChange={event => { setPlaying(false); setIndex(Number(event.target.value) - 1); }} /></label>
      <span>{index + 1} of {scenes.length}</span>
    </div>
  </section>;
}
