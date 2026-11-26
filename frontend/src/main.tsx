import { StrictMode, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ArrowUp, ArrowUpRight, BookOpen, CircleHelp, FileSearch, FileText, Layers3,
  Link2, LoaderCircle, MessageSquare, Plus, ShieldCheck, X,
} from 'lucide-react';
import './styles.css';

type Source = {
  label: string;
  document_name: string;
  doc_id: string;
  version: number;
  chunk_id: string;
  page: number | null;
  excerpt: string;
};

type Answer = {
  status: 'ANSWERED' | 'NO_CONTEXT' | 'UNSUPPORTED';
  answer: string;
  sources: Source[];
};

type Turn = { id: number; question: string; answer?: Answer; error?: string };
type Conversation = { id: number; workspace: string; turns: Turn[] };
type SelectedSource = { turnId: number; source: Source };

const defaultWorkspace = 'WS_IMPORT_DEMO';
const prompts = [
  { icon: FileSearch, title: 'Find a specific policy', question: 'How many days of paid leave does a full-time employee receive per year?' },
  { icon: FileText, title: 'Summarize a document', question: 'Summarize the key points of the leave policy.' },
  { icon: CircleHelp, title: 'Clarify a requirement', question: 'How far in advance should employees request leave?' },
];

function answerText(answer: Answer) {
  if (answer.status === 'NO_CONTEXT') return 'No eligible passages were found in this workspace.';
  if (answer.status === 'UNSUPPORTED') return 'The available passages did not support an answer with reliable citations.';
  return answer.answer;
}

function requestError(status: number) {
  if (status === 403) return 'You do not have access to this workspace.';
  if (status === 422) return 'Check your workspace ID and question, then try again.';
  if (status === 502 || status === 503) return 'The backend could not complete this request. Check that the backend, Fabric gateway, and Ollama are running.';
  return 'The request failed. Please try again.';
}

function App() {
  const [workspace, setWorkspace] = useState(defaultWorkspace);
  const [workspaceDraft, setWorkspaceDraft] = useState(defaultWorkspace);
  const [editingWorkspace, setEditingWorkspace] = useState(false);
  const [question, setQuestion] = useState('');
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeChatId, setActiveChatId] = useState<number | null>(null);
  const workspaceChats = conversations.filter((chat) => chat.workspace === workspace);
  const turns = workspaceChats.find((chat) => chat.id === activeChatId)?.turns ?? [];
  const [pending, setPending] = useState(false);
  const [panelOpen, setPanelOpen] = useState(() => window.matchMedia('(min-width: 821px)').matches);
  const [selected, setSelected] = useState<SelectedSource | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const latest = useRef<HTMLDivElement>(null);
  const nextTurn = useRef(0);

  function openChat(chatId: number | null) {
    setActiveChatId(chatId);
    setSelected(null);
    setQuestion('');
    composer.current?.focus();
  }

  function changeWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = workspaceDraft.trim();
    if (!value || pending) return;
    if (value !== workspace) {
      setWorkspace(value);
      openChat(null);
    }
    setEditingWorkspace(false);
  }

  function selectSource(turnId: number, source: Source) {
    setSelected({ turnId, source });
    setPanelOpen(true);
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (!text || pending) return;
    const id = ++nextTurn.current;
    const chatId = activeChatId ?? id;
    const turn = { id, question: text };
    if (activeChatId === null) {
      setConversations((previous) => [{ id: chatId, workspace, turns: [turn] }, ...previous]);
      setActiveChatId(chatId);
    } else {
      setConversations((previous) => previous.map((chat) =>
        chat.id === chatId ? { ...chat, turns: [...chat.turns, turn] } : chat,
      ));
    }

    function updateTurn(fields: Partial<Pick<Turn, 'answer' | 'error'>>) {
      setConversations((previous) => previous.map((chat) => chat.id === chatId
        ? { ...chat, turns: chat.turns.map((entry) => entry.id === id ? { ...entry, ...fields } : entry) }
        : chat));
    }
    setQuestion('');
    setSelected(null);
    setPending(true);
    requestAnimationFrame(() => latest.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }));
    try {
      const response = await fetch(`/api/workspaces/${encodeURIComponent(workspace)}/chat`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: text }),
      });
      if (!response.ok) throw new Error(requestError(response.status));
      const result: Answer = await response.json();
      if (!Array.isArray(result.sources) || typeof result.answer !== 'string') {
        throw new Error('The backend returned an invalid response.');
      }
      updateTurn({ answer: result });
      if (result.sources[0]) setSelected({ turnId: id, source: result.sources[0] });
    } catch (error) {
      const message = error instanceof TypeError
        ? 'Could not reach ChainRAG. Check that the frontend and backend are running.'
        : error instanceof Error && !(error instanceof SyntaxError)
          ? error.message : 'The backend returned an invalid response.';
      updateTurn({ error: message });
      setQuestion((draft) => draft || text);
    } finally {
      setPending(false);
      requestAnimationFrame(() => latest.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }));
    }
  }

  const sourceTurn = selected
    ? turns.find((turn) => turn.id === selected.turnId)
    : turns.at(-1);
  const sources = sourceTurn?.answer?.sources ?? [];

  return (
    <div className={`shell ${panelOpen ? '' : 'sources-closed'}`}>
      <aside className="sidebar">
        <div className="brand"><span className="brand-icon"><Link2 size={21} /></span><span>Chain<span className="accent">RAG</span></span></div>
        <div className="workspace-section">
          <span className="label">Workspace</span>
          {editingWorkspace ? (
            <form className="workspace-form" onSubmit={changeWorkspace}>
              <input aria-label="Workspace ID" value={workspaceDraft} onChange={(event) => setWorkspaceDraft(event.target.value)} autoFocus maxLength={100} />
              <button type="submit" className="small-action" disabled={!workspaceDraft.trim() || pending}>Apply</button>
              <button type="button" className="icon-button" aria-label="Cancel workspace change" onClick={() => setEditingWorkspace(false)}><X size={16} /></button>
            </form>
          ) : (
            <button className="workspace-button" disabled={pending} onClick={() => { setWorkspaceDraft(workspace); setEditingWorkspace(true); }}>
              <Layers3 size={17} /><span>{workspace}</span><ArrowUpRight size={14} />
            </button>
          )}
        </div>
        <button className="new-chat" disabled={pending} onClick={() => openChat(null)}><Plus size={18} /> New chat</button>
        {workspaceChats.length > 0 && (
          <nav className="chat-history" aria-label="Conversations">
            <span className="label">Conversations</span>
            {workspaceChats.map((chat) => (
              <button type="button" className="history-chat" key={chat.id} disabled={pending}
                aria-current={chat.id === activeChatId ? 'true' : undefined}
                title={chat.turns[0].question} onClick={() => openChat(chat.id)}>
                <MessageSquare size={15} /><span>{chat.turns[0].question}</span>
              </button>
            ))}
          </nav>
        )}
        <div className="sidebar-footer"><ShieldCheck size={18} /><span>Sources checked before generation</span></div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="topbar-title"><MessageSquare size={18} /><h1>Document chat</h1></div>
          <button className="outline-button" aria-expanded={panelOpen} aria-controls="sources" onClick={() => setPanelOpen(!panelOpen)}><BookOpen size={16} /> Sources</button>
        </header>
        <div className="content">
          {turns.length === 0 ? (
            <section className="welcome" aria-labelledby="welcome-heading">
              <div className="hero-mark"><Link2 size={34} strokeWidth={1.65} /></div>
              <h2 id="welcome-heading">Ask your documents<span className="accent">.</span></h2>
              <p>Get answers grounded in approved documents, with sources you can inspect.</p>
              <div className="prompt-grid">
                {prompts.map(({ icon: Icon, title, question: example }) => (
                  <button className="prompt-card" key={title} onClick={() => { setQuestion(example); composer.current?.focus(); }}>
                    <Icon size={20} /><span>{title}</span><ArrowUpRight size={15} className="prompt-arrow" />
                  </button>
                ))}
              </div>
            </section>
          ) : (
            <section className="conversation" aria-label="Conversation" aria-live="polite">
              {turns.map((turn) => (
                <article key={turn.id} className="turn">
                  <div className="user-message">{turn.question}</div>
                  <div className="assistant-message">
                    <span className="message-mark"><Link2 size={17} /></span>
                    <div className="assistant-body">
                      <span className="message-author">ChainRAG</span>
                      {turn.answer ? <p className="answer-text">
                        {answerText(turn.answer).split(/(\[S\d+\])/g).map((part, index) => {
                          const source = turn.answer?.sources.find((item) => `[${item.label}]` === part);
                          return source ? <button key={index} className="citation" onClick={() => selectSource(turn.id, source)}>{part}</button> : part;
                        })}
                      </p> : turn.error ? <p className="error" role="alert">{turn.error}</p>
                        : <p className="waiting"><LoaderCircle size={17} /> Generating an answer…</p>}
                    </div>
                  </div>
                </article>
              ))}
            </section>
          )}
          <div ref={latest} />
        </div>
        <form className="composer" onSubmit={send}>
          <label className="sr-only" htmlFor="question">Ask a question</label>
          <textarea id="question" ref={composer} placeholder="Ask a question about your documents…" maxLength={2000} rows={2} value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} />
          <button type="submit" aria-label="Send question" className="send" disabled={pending || !question.trim()}>{pending ? <LoaderCircle size={20} /> : <ArrowUp size={20} />}</button>
        </form>
      </main>

      {panelOpen && <aside id="sources" className="source-panel" aria-label="Sources">
        <header className="panel-heading"><div><BookOpen size={17} /><h2>Sources</h2></div><button className="icon-button" aria-label="Close sources" onClick={() => setPanelOpen(false)}><X size={18} /></button></header>
        {sources.length === 0 ? <div className="source-empty">
          <span className="source-icon"><FileText size={23} /></span>
          <h3>No sources yet</h3>
          <p>Document excerpts and version details will appear here when an answer cites them.</p>
        </div> : <div className="source-list">
          {sources.map((source) => {
            const active = selected?.source.chunk_id === source.chunk_id;
            return <article key={source.chunk_id} className={`source-card ${active ? 'selected' : ''}`}>
              <button className="source-card-title" aria-expanded={active} onClick={() => selectSource(sourceTurn!.id, source)}>
                <span className="source-tag">{source.label}</span><span>{source.document_name}</span>
              </button>
              <p className="source-meta">Version {source.version}{source.page !== null && ` · Page ${source.page}`}</p>
              {active && <><blockquote>{source.excerpt}</blockquote><p className="document-id"><span>Document ID</span><code>{source.doc_id}</code></p></>}
            </article>;
          })}
        </div>}
      </aside>}
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
