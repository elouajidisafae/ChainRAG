import { DocumentOverview } from './DocumentOverview';
import { WorkspaceOverview } from './WorkspaceOverview';
import { StrictMode, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ArrowUp, ArrowUpRight, BookOpen, CircleHelp, FileSearch, FileText, Layers3,
  Link2, LoaderCircle, MessageSquare, Moon, Plus, ShieldCheck, Sun, Users, X,
} from 'lucide-react';
import { AdminAuditAccess } from './AdminAuditAccess';
import { AdminDashboard } from './AdminDashboard';
import { AdminMaintenance } from './AdminMaintenance';
import { AdminUsers } from './AdminUsers';
import { AdminWorkspaces } from './AdminWorkspaces';
import { CorrectionRequests, caseStatusLabels } from './CorrectionCase';
import { AnswerReports, ReportAnswer } from './AnswerReports';
import { MyActivity } from './MyActivity';
import { AuditReports } from './AuditReports';
import { DocumentList } from './DocumentList';
import { Documents } from './Documents';
import { WorkspaceMembers } from './WorkspaceMembers';
import './styles.css';

type Source = {
  label: string;
  document_name: string;
  doc_id: string;
  version: number;
  chunk_id: string;
  page: number | null;
  excerpt: string;
  verification?: { document_status: 'APPROVED'; merkle_root: string; fabric_state_sha256: string } | null;
};

type ReportResolution = { outcome: "NO_ISSUE_FOUND"; note: string };

type Answer = {
  status: 'ANSWERED' | 'NO_CONTEXT' | 'UNSUPPORTED' | 'SOURCE_UNAVAILABLE';
  conversation_id?: string | null;
  query_id?: string | null;
  reported?: boolean;
  report_status?: string | null;
  report_resolution?: ReportResolution;
  answer: string;
  sources: Source[];
};

type Turn = { id: string; question: string; answer?: Answer; error?: string };
type Conversation = { id: string; workspace: string; title: string; turns: Turn[] };
type Session = { history_enabled: boolean; user_id: string | null; is_system_admin?: boolean };
type Workspace = { workspace_id: string; name: string; role: string };
type ConversationSummary = Pick<Conversation, 'id' | 'title'>;
type SelectedSource = { turnId: string; source: Source };

type WorkspaceView = 'chat' | 'documents' | 'workspace-overview' | 'document-overview' | 'review' | 'members' | 'audit' | 'admin' | 'activity';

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
  if (status === 401) return 'Your session has expired. Reload the page to sign in again.';
  if (status === 404) return 'This conversation is unavailable.';
  if (status === 403) return 'You do not have access to this workspace.';
  if (status === 422) return 'Check your workspace ID and question, then try again.';
  if (status === 502 || status === 503) return 'The backend could not complete this request. Check that the backend, Fabric gateway, and Ollama are running.';
  return 'The request failed. Please try again.';
}

function App() {
  const [theme, setTheme] = useState<'dark' | 'light'>(() => localStorage.getItem('chainrag.theme') === 'light' ? 'light' : 'dark');
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#090e15' : '#f3f8f8');
    localStorage.setItem('chainrag.theme', theme);
  }, [theme]);
  const [session, setSession] = useState<Session | null>(null);
  const [sessionError, setSessionError] = useState('');
  const [userId, setUserId] = useState('');
  const [password, setPassword] = useState('');
  const [signingIn, setSigningIn] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/auth/session', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then(setSession)
      .catch(() => {
        if (!controller.signal.aborted) setSessionError('Could not reach ChainRAG. Check the backend and reload.');
      });
    return () => controller.abort();
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSigningIn(true);
    setSessionError('');
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId, password }),
      });
      if (!response.ok) {
        setSessionError(response.status === 401 ? 'Invalid account ID or password.' : requestError(response.status));
        return;
      }
      const account = await response.json();
      setSession({ history_enabled: true, user_id: account.user_id, is_system_admin: account.is_system_admin });
    } catch {
      setSessionError('Could not reach ChainRAG. Try again.');
    } finally {
      setPassword('');
      setSigningIn(false);
    }
  }

  if (!session) return <main className="session-screen"><p role="status">{sessionError || 'Connecting to ChainRAG…'}</p></main>;

  if (session.history_enabled && !session.user_id) return (
    <main className="session-screen">
      <form className="login-card" onSubmit={signIn}>
        <div className="brand"><span className="brand-icon"><Link2 size={21} /></span><span>Chain<span className="accent">RAG</span></span></div>
        <h1>Sign in</h1>
        <label>Account ID<input autoComplete="username" value={userId} onChange={(event) => setUserId(event.target.value)} required maxLength={128} /></label>
        <label>Password<input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required maxLength={256} /></label>
        {sessionError && <p className="error" role="alert">{sessionError}</p>}
        <button className="small-action" disabled={signingIn}>{signingIn ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </main>
  );

  return <WorkspaceApp theme={theme} onThemeChange={() => setTheme(value => value === 'dark' ? 'light' : 'dark')} session={session} onSignedOut={() => setSession({ history_enabled: true, user_id: null })} />;
}

function WorkspaceApp({ session, onSignedOut, theme, onThemeChange }: {
  session: Session; onSignedOut: () => void; theme: 'dark' | 'light'; onThemeChange: () => void;
}) {
  const preferenceKey = session.user_id ? `chainrag.workspace.${session.user_id}` : '';
  const [workspaceSelection, setWorkspace] = useState(() => preferenceKey ? localStorage.getItem(preferenceKey) ?? '' : '');
  const [availableWorkspaces, setAvailableWorkspaces] = useState<Workspace[]>([]);
  const [workspacesRevision, setWorkspacesRevision] = useState(0);
  const [workspacesLoading, setWorkspacesLoading] = useState(session.history_enabled);
  const [workspaceError, setWorkspaceError] = useState('');
  const [requestedView, setView] = useState<WorkspaceView | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadFormOpen, setUploadFormOpen] = useState(false);
  const [adminPage, setAdminPage] = useState<'dashboard' | 'workspaces' | 'users' | 'maintenance'>('dashboard');
  const [adminUserPage, setAdminUserPage] = useState<'accounts' | 'managers' | 'auditors'>('accounts');
  const documentWorkspaces = availableWorkspaces.filter((item) => ['Document Manager', 'Workspace Manager'].includes(item.role));
  const uploadWorkspaces = documentWorkspaces.filter(item => item.role === 'Document Manager');
  const reviewWorkspaces = availableWorkspaces.filter((item) => item.role === 'Workspace Manager');
  const auditWorkspaces = availableWorkspaces.filter((item) => item.role === 'Auditor');
  const chatWorkspaces = availableWorkspaces.filter((item) => item.role === 'End User');
  const canChat = !session.history_enabled || chatWorkspaces.length > 0;
  const availablePages: WorkspaceView[] = [];
  if (canChat) availablePages.push('chat');
  if (reviewWorkspaces.length) availablePages.push('workspace-overview', 'review', 'members');
  if (uploadWorkspaces.length) availablePages.push('document-overview');
  if (documentWorkspaces.length) availablePages.push('documents');
  if (auditWorkspaces.length) availablePages.push('audit');
  if (session.is_system_admin) availablePages.push('admin');
  const canOpenRequestedPage = requestedView === 'activity' ? session.history_enabled
    : requestedView !== null && availablePages.includes(requestedView);
  const view = canOpenRequestedPage ? requestedView : availablePages[0] ?? null;
  const showDocuments = view === 'documents';
  const showReview = view === 'review';
  const showDocumentOverview = view === 'document-overview';
  const showWorkspaceOverview = view === 'workspace-overview';
  const showMembers = view === 'members';
  const showAudit = view === 'audit';
  const showChat = view === 'chat';
  const showAdmin = view === 'admin';
  const showActivity = view === 'activity';
  const viewWorkspaces = showAudit ? auditWorkspaces : showDocumentOverview ? uploadWorkspaces : showDocuments ? documentWorkspaces
    : showWorkspaceOverview || showReview || showMembers ? reviewWorkspaces : chatWorkspaces;
  const singleWorkspace = viewWorkspaces.length === 1 ? viewWorkspaces[0] : undefined;
  const activeWorkspace = singleWorkspace ?? viewWorkspaces.find((item) => item.workspace_id === workspaceSelection);
  const workspace = session.history_enabled ? activeWorkspace?.workspace_id ?? '' : workspaceSelection;
  const canUpload = activeWorkspace?.role === 'Document Manager';
  const canChooseWorkspace = !session.history_enabled || viewWorkspaces.length > 0;
  const [documentsRevision, setDocumentsRevision] = useState(0);
  const [workspaceDraft, setWorkspaceDraft] = useState(defaultWorkspace);
  const [editingWorkspace, setEditingWorkspace] = useState(false);
  const [question, setQuestion] = useState('');
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const workspaceChats = conversations.filter((chat) => chat.workspace === workspace);
  const turns = workspaceChats.find((chat) => chat.id === activeChatId)?.turns ?? [];
  const hasTrackedReport = turns.some(turn => turn.answer?.report_status && turn.answer.report_status !== 'RESOLVED');
  const [historyError, setHistoryError] = useState('');
  const [historyLoading, setHistoryLoading] = useState(session.history_enabled);
  const [pending, setPending] = useState(false);
  const [panelOpen, setPanelOpen] = useState(() => window.matchMedia('(min-width: 821px)').matches);
  const showSources = panelOpen && showChat && Boolean(workspace);
  const [selected, setSelected] = useState<SelectedSource | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const latest = useRef<HTMLDivElement>(null);
  const nextTurn = useRef(0);

  const historyPath = `/api/workspaces/${encodeURIComponent(workspace)}/conversations`;

  useEffect(() => {
    if (!session.history_enabled) return;
    const controller = new AbortController();
    setWorkspacesLoading(true);
    setWorkspaceError('');
    fetch('/api/workspaces', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(requestError(response.status));
        return response.json();
      })
      .then((items: Workspace[]) => {
        if (controller.signal.aborted) return;
        setAvailableWorkspaces(items);
      })
      .catch(() => {
        if (!controller.signal.aborted) setWorkspaceError('Could not load your workspaces. Reload to try again.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setWorkspacesLoading(false);
      });
    return () => controller.abort();
  }, [session.history_enabled, workspacesRevision]);

  useEffect(() => {
    if (!session.history_enabled || !workspace || !showChat) return;
    const controller = new AbortController();
    setHistoryError('');
    setHistoryLoading(true);
    fetch(historyPath, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(requestError(response.status));
        return response.json();
      })
      .then((items: ConversationSummary[]) => {
        if (!controller.signal.aborted) setConversations((previous) => [
          ...previous.filter((chat) => chat.workspace !== workspace),
          ...items.map((item) => ({ ...item, workspace, turns: previous.find(chat => chat.id === item.id)?.turns ?? [] })),
        ]);
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setConversations((previous) => previous.filter((chat) => chat.workspace !== workspace));
          setHistoryError(error.message);
        }
      })
      .finally(() => { if (!controller.signal.aborted) setHistoryLoading(false); });
    return () => controller.abort();
  }, [historyPath, session.history_enabled, showChat, workspace]);

  useEffect(() => {
    if (!session.history_enabled || !showChat || !hasTrackedReport || !activeChatId || activeChatId.startsWith('local-')) return;
    const controller = new AbortController();
    const statusPath = `${historyPath}/${encodeURIComponent(activeChatId)}/report-statuses`;
    let checking = false;
    async function refreshReportStatuses() {
      if (checking || controller.signal.aborted || document.hidden) return;
      checking = true;
      try {
        const response = await fetch(statusPath, { signal: controller.signal });
        if (!response.ok || controller.signal.aborted) return;
        const updates: { query_id: string; report_status: string; report_resolution?: ReportResolution }[] = await response.json();
        if (controller.signal.aborted) return;
        const statuses = new Map(updates.map(item => [item.query_id, item]));
        setConversations(previous => previous.map(chat => chat.id !== activeChatId ? chat : {
          ...chat, turns: chat.turns.map(turn => {
            const update = statuses.get(turn.answer?.query_id ?? '');
            if (!update || !turn.answer || (turn.answer.report_status === update.report_status
              && turn.answer.report_resolution?.note === update.report_resolution?.note)) return turn;
            return { ...turn, answer: { ...turn.answer, reported: true,
              report_status: update.report_status, report_resolution: update.report_resolution } };
          }),
        }));
      } catch {
        // Keep the last known status until the next refresh.
      } finally {
        checking = false;
      }
    }
    void refreshReportStatuses();
    const timer = window.setInterval(refreshReportStatuses, 20_000);
    document.addEventListener('visibilitychange', refreshReportStatuses);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshReportStatuses);
    };
  }, [activeChatId, hasTrackedReport, historyPath, session.history_enabled, showChat]);

  async function signOut() {
    setPending(true);
    try {
      const response = await fetch('/api/auth/logout', { method: 'POST' });
      if (!response.ok) throw new Error(requestError(response.status));
      onSignedOut();
    } catch {
      setHistoryError('Could not sign out. Try again.');
    } finally {
      setPending(false);
    }
  }

  async function restoreChat(chatId: string, targetWorkspace = workspace) {
    if (!session.history_enabled || chatId.startsWith('local-')) {
      openChat(chatId);
      return;
    }
    openChat(null);
    setPending(true);
    setHistoryError('');
    try {
      const response = await fetch(`/api/workspaces/${encodeURIComponent(targetWorkspace)}/conversations/${encodeURIComponent(chatId)}`);
      if (!response.ok) throw new Error(requestError(response.status));
      const restored: { title: string; turns: Array<Omit<Turn, 'id'> & { id: number }> } = await response.json();
      const restoredTurns = restored.turns.map((turn) => ({ ...turn, id: `saved-${turn.id}` }));
      setConversations(previous => {
        const item = { id: chatId, workspace: targetWorkspace, title: restored.title, turns: restoredTurns };
        return previous.some(chat => chat.id === chatId)
          ? previous.map(chat => chat.id === chatId ? item : chat)
          : [item, ...previous];
      });
      openChat(chatId);
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : 'Could not open the conversation.');
    } finally {
      setPending(false);
    }
  }

  function resumeConversation(targetWorkspace: string, chatId: string) {
    if (pending || !chatWorkspaces.some(item => item.workspace_id === targetWorkspace)) return;
    chooseWorkspace(targetWorkspace);
    setView('chat');
    void restoreChat(chatId, targetWorkspace);
  }

  function openPage(nextView: WorkspaceView) {
    if (view === nextView || pending || uploading) return;
    if (workspace) setWorkspace(workspace);
    setView(nextView);
    setUploadFormOpen(false);
    setEditingWorkspace(false);
    setHistoryError('');
    openChat(null);
  }

  function openChat(chatId: string | null) {
    setActiveChatId(chatId);
    setSelected(null);
    setQuestion('');
    composer.current?.focus();
  }

  function changeWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = workspaceDraft.trim();
    chooseWorkspace(value);
    setEditingWorkspace(false);
  }

  function chooseWorkspace(value: string) {
    if (!value || pending || uploading) return;
    if (value !== workspace) {
      setWorkspace(value);
      if (preferenceKey) localStorage.setItem(preferenceKey, value);
      setUploadFormOpen(false);
      if (session.history_enabled) {
        setHistoryLoading(showChat);
        setConversations([]);
      }
      openChat(null);
    }
  }

  function selectSource(turnId: string, source: Source) {
    setSelected({ turnId, source });
    setPanelOpen(true);
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (!workspace || !text || pending || historyLoading) return;
    const id = `local-${++nextTurn.current}`;
    const chatId = activeChatId ?? id;
    const turn = { id, question: text };
    if (activeChatId === null) {
      setConversations((previous) => [{ id: chatId, workspace, title: text, turns: [turn] }, ...previous]);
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
        body: JSON.stringify({ question: text, ...(session.history_enabled && !chatId.startsWith('local-') ? { conversation_id: chatId } : {}) }),
      });
      if (!response.ok) throw new Error(requestError(response.status));
      const result: Answer = await response.json();
      if (!Array.isArray(result.sources) || typeof result.answer !== 'string') {
        throw new Error('The backend returned an invalid response.');
      }
      updateTurn({ answer: result });
      if (result.conversation_id && result.conversation_id !== chatId) {
        const savedId = result.conversation_id;
        setConversations((previous) => previous.map((chat) => chat.id === chatId ? { ...chat, id: savedId } : chat));
        setActiveChatId(savedId);
      }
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

  const fullWorkspacePage = showDocumentOverview || showWorkspaceOverview || showDocuments || showReview || showMembers || showAudit;
  const workspaceControl = <div className="workspace-section">
      <label className="label" htmlFor={session.history_enabled && viewWorkspaces.length > 1 ? 'workspace-select' : undefined}>Workspace</label>
      {session.history_enabled ? (
        <>
          {singleWorkspace && <div className="workspace-current"><Layers3 size={16} /><strong>{singleWorkspace.name}</strong></div>}
          {viewWorkspaces.length > 1 && <select id="workspace-select" className="workspace-select" value={workspace}
            disabled={pending || uploading || workspacesLoading}
            onChange={(event) => chooseWorkspace(event.target.value)}>
            <option value="" disabled>Choose a workspace</option>
            {viewWorkspaces.map((item) => <option key={item.workspace_id} value={item.workspace_id}>{item.name}</option>)}
          </select>}
          {activeWorkspace && <p className="workspace-role">{activeWorkspace.role}</p>}
          {workspaceError && <p className="error history-error" role="alert">{workspaceError}</p>}
        </>
      ) : editingWorkspace ? (
        <form className="workspace-form" onSubmit={changeWorkspace}>
          <input aria-label="Workspace ID" value={workspaceDraft} onChange={(event) => setWorkspaceDraft(event.target.value)} autoFocus maxLength={100} />
          <button type="submit" className="small-action" disabled={!workspaceDraft.trim() || pending}>Apply</button>
          <button type="button" className="icon-button" aria-label="Cancel workspace change" onClick={() => setEditingWorkspace(false)}><X size={16} /></button>
        </form>
      ) : (
        <button className="workspace-button" disabled={pending} onClick={() => { setWorkspaceDraft(workspace || defaultWorkspace); setEditingWorkspace(true); }}>
          <Layers3 size={17} /><span>{workspace || 'Choose a workspace'}</span><ArrowUpRight size={14} />
        </button>
      )}
    </div>;


  return (
    <div className={`shell ${showSources ? '' : 'sources-closed'} ${showAdmin ? 'admin-layout' : ''} ${showAdmin && adminPage === 'users' ? 'admin-users-layout' : ''} ${showActivity ? 'activity-layout' : ''} ${fullWorkspacePage ? 'workspace-layout' : ''}`}>
      <header className="app-header">
        <div className="brand"><span className="brand-icon"><Link2 size={21} /></span><span>Chain<span className="accent">RAG</span></span></div>
        <nav className="primary-nav" aria-label="Main navigation">
          {canChat && <button className="outline-button" disabled={pending || uploading} aria-current={showChat ? 'page' : undefined}
            onClick={() => openPage('chat')}><MessageSquare size={16} /> Chat</button>}
          {reviewWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showWorkspaceOverview ? 'page' : undefined} onClick={() => openPage('workspace-overview')}><Layers3 size={16} /> Workspace Overview</button>}
          {uploadWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showDocumentOverview ? 'page' : undefined} onClick={() => openPage('document-overview')}><Layers3 size={16} /> Document Overview</button>}
          {documentWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showDocuments ? 'page' : undefined} onClick={() => openPage('documents')}><FileText size={16} /> Documents</button>}
          {reviewWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showReview ? 'page' : undefined} onClick={() => openPage('review')}><ShieldCheck size={16} /> Review</button>}
          {reviewWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showMembers ? 'page' : undefined} onClick={() => openPage('members')}><Users size={16} /> Members</button>}
          {auditWorkspaces.length > 0 && <button className="outline-button" disabled={pending || uploading}
            aria-current={showAudit ? 'page' : undefined} onClick={() => openPage('audit')}><ShieldCheck size={16} /> Audit</button>}
          {session.is_system_admin && (['dashboard', 'workspaces', 'users', 'maintenance'] as const).map(page =>
            <button key={page} className="outline-button" disabled={pending || uploading}
              aria-current={showAdmin && adminPage === page ? 'page' : undefined}
              onClick={() => { setAdminPage(page); openPage('admin'); }}>
              {{ dashboard: 'Dashboard', workspaces: 'Workspaces', users: 'Users', maintenance: 'Maintenance' }[page]}
            </button>)}
          {session.history_enabled && <button className="outline-button" disabled={pending || uploading}
            aria-current={showActivity ? 'page' : undefined} onClick={() => openPage('activity')}>
            {session.is_system_admin ? 'Activity' : 'My Activity'}
          </button>}
        </nav>
        <div className="account-actions">
          <button type="button" className="icon-button theme-toggle" onClick={onThemeChange}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}>
            {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          {session.user_id && <>
            <strong className="account-name" title={session.user_id}>{session.user_id}</strong>
            <button className="outline-button" disabled={pending || uploading} onClick={() => void signOut()}>Sign out</button>
          </>}
        </div>
      </header>
      {showAdmin && adminPage === 'users' && <nav className="admin-nav admin-tabs admin-user-tabs" aria-label="User management">
        {([['accounts', 'Accounts'], ['managers', 'Manager access'], ['auditors', 'Audit access']] as const).map(([id, label]) =>
          <button key={id} className="outline-button" disabled={uploading} aria-current={adminUserPage === id ? 'page' : undefined}
            onClick={() => setAdminUserPage(id)}>{label}</button>)}
      </nav>}
      {showActivity || fullWorkspacePage || showAdmin ? null : <aside className="sidebar" aria-label="Page controls">
        {workspaceControl}
        {showChat && workspace && <button className="new-chat" disabled={pending || uploading} onClick={() => openChat(null)}><Plus size={18} /> New chat</button>}
        {showChat && workspaceChats.length > 0 && (
          <nav className="chat-history" aria-label="Conversations">
            <span className="label">Conversations</span>
            {workspaceChats.map((chat) => (
              <button type="button" className="history-chat" key={chat.id} disabled={pending || uploading}
                aria-current={chat.id === activeChatId ? 'true' : undefined}
                title={chat.title} onClick={() => void restoreChat(chat.id)}>
                <MessageSquare size={15} /><span>{chat.title}</span>
              </button>
            ))}
          </nav>
        )}
        {showChat && historyError && <p className="error history-error" role="alert">{historyError}</p>}
        {showChat && workspace && <div className="sidebar-footer"><ShieldCheck size={18} /><span>Sources checked before generation</span></div>}
      </aside>}

      {showActivity ? <MyActivity admin={Boolean(session.is_system_admin)} onOpenConversation={resumeConversation} initialWorkspace={availableWorkspaces.some(item => item.workspace_id === workspaceSelection) ? workspaceSelection : ''} />
        : showAdmin ? (adminPage === 'dashboard' ? <AdminDashboard /> : adminPage === 'maintenance' ? <AdminMaintenance /> : adminPage === 'users' && adminUserPage !== 'auditors' ? <AdminUsers key={adminUserPage} managersOnly={adminUserPage === 'managers'} onBusy={setUploading} />
        : adminPage === 'users' && adminUserPage === 'auditors' ? <AdminAuditAccess onBusy={setUploading} onChanged={() => setWorkspacesRevision(value => value + 1)} />
        : <AdminWorkspaces onBusy={setUploading} onCreated={() => setWorkspacesRevision((value) => value + 1)} />) : showAudit ? <AuditReports workspaces={auditWorkspaces} onBusy={setUploading} /> : !workspace || !view ? <main className="main">
        <header className="topbar"><div className="topbar-title"><Layers3 size={18} /><h1>{showChat ? 'Document chat' : showDocuments ? 'Documents' : showMembers ? 'Members' : showAudit ? 'Audit' : showReview ? 'Review' : showWorkspaceOverview ? 'Workspace Overview' : showDocumentOverview ? 'Document Overview' : 'Workspaces'}</h1></div>{fullWorkspacePage && workspaceControl}</header>
        <section className="workspace-empty" aria-live="polite">
          <span className="source-icon"><Layers3 size={23} /></span>
          {workspacesLoading ? <h2>Loading workspaces…</h2> : workspaceError ? <h2>Workspaces unavailable</h2>
            : canChooseWorkspace ? <><h2>Select a workspace</h2><p>Choose an available workspace to continue.</p></>
            : <><h2>No workspaces available</h2><p>You have no active workspace memberships.</p></>}
        </section>
      </main> : showDocumentOverview ? <DocumentOverview key={workspace} workspace={workspace} workspaceName={activeWorkspace?.name ?? workspace}
        workspaceControl={workspaceControl} userId={session.user_id} onBusy={setUploading} /> : showWorkspaceOverview ? <WorkspaceOverview key={workspace} workspace={workspace}
        workspaceControl={workspaceControl} userId={session.user_id} onBusy={setUploading} onReview={() => openPage('review')} /> : showMembers ? <WorkspaceMembers key={workspace} workspace={workspace}
        workspaceControl={workspaceControl} onBusy={setUploading} /> : showReview ? <main className="main">
        <header className="topbar"><div className="topbar-title"><ShieldCheck size={18} /><h1>Review</h1></div>{workspaceControl}</header>
        <div className="documents-content">
          <DocumentList key={`review-${workspace}`} workspace={workspace} review userId={session.user_id} revision={documentsRevision} onBusy={setUploading}
            onDecision={() => setDocumentsRevision(value => value + 1)} />
          <AnswerReports key={`reports-${workspace}`} workspace={workspace} userId={session.user_id} documentsRevision={documentsRevision} onBusy={setUploading} />
        </div>
      </main> : showDocuments ? <main className="main">
        <header className="topbar"><div className="topbar-title"><FileText size={18} /><h1>Documents</h1></div>{workspaceControl}</header>
        <div className="documents-content">
          {canUpload && <button className="upload-submit" disabled={uploading}
            aria-expanded={uploadFormOpen} onClick={() => setUploadFormOpen(!uploadFormOpen)}>
            <Plus size={17} /> {uploadFormOpen ? 'Close upload' : 'New upload'}
          </button>}
          {canUpload && uploadFormOpen && <Documents key={`upload-${workspace}`} workspace={workspace} workspaceName={activeWorkspace?.name ?? workspace}
            onUploading={setUploading} onUploaded={() => setDocumentsRevision((value) => value + 1)} />}
          {canUpload && <CorrectionRequests key={`corrections-${workspace}`} workspace={workspace} onBusy={setUploading} />}
          <DocumentList key={`list-${workspace}`} workspace={workspace} canUploadVersion={canUpload} canRevoke={activeWorkspace?.role === 'Workspace Manager'} revision={documentsRevision} onBusy={setUploading} />
        </div>
      </main> : <main className="main">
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
                      {turn.answer?.status === 'SOURCE_UNAVAILABLE' && <button className="outline-button" disabled={pending}
                        onClick={() => { setQuestion(turn.question); composer.current?.focus(); }}>Ask again</button>}
                      {turn.answer?.query_id && <details className="answer-details">
                        <summary>Answer details</summary><p className="source-meta">Query ID <code>{turn.answer.query_id}</code></p>
                        {turn.answer.report_resolution?.outcome === 'NO_ISSUE_FOUND' && <div className="case-note">
                          <h4>Report reviewed · No issue found</h4>
                          <p>{turn.answer.report_resolution.note}</p>
                        </div>}
                      </details>}
                      {turn.answer?.report_status && <p className="source-meta">Report status: {caseStatusLabels[turn.answer.report_status] ?? turn.answer.report_status}</p>}
                      {turn.answer?.status === 'ANSWERED' && turn.answer.query_id &&
                        <ReportAnswer key={turn.answer.query_id} workspace={workspace} queryId={turn.answer.query_id} question={turn.question} answer={turn.answer.answer} sources={turn.answer.sources} reported={turn.answer.reported}
                          onReported={() => setConversations(previous => previous.map(chat => chat.id !== activeChatId ? chat : {
                            ...chat, turns: chat.turns.map(item => item.id !== turn.id || !item.answer ? item : {
                              ...item, answer: { ...item.answer, reported: true, report_status: item.answer.report_status ?? 'OPEN' },
                            }),
                          }))} />}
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
          <textarea id="question" ref={composer} placeholder="Ask a question about your documents…" maxLength={2000} rows={2} value={question} disabled={!workspace}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} />
          <button type="submit" aria-label="Send question" className="send" disabled={!workspace || pending || historyLoading || !question.trim()}>{pending ? <LoaderCircle size={20} /> : <ArrowUp size={20} />}</button>
        </form>
      </main>}

      {showSources && <aside id="sources" className="source-panel" aria-label="Sources">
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
              {source.verification && <span className="source-verified"><ShieldCheck size={13} /> Verified at answer time</span>}
              {active && <>
                <blockquote>{source.excerpt}</blockquote>
                <dl className="version-evidence source-evidence">
                  <div><dt>Cited chunk ID</dt><dd><code>{source.chunk_id}</code></dd></div>
                  <div><dt>Document ID</dt><dd><code>{source.doc_id}</code></dd></div>
                  {source.verification && <>
                    <div><dt>Fabric status at answer time</dt><dd>Approved</dd></div>
                    <div><dt>Merkle proof</dt><dd>Verified against the registered root</dd></div>
                    <div><dt>Merkle root</dt><dd><code>{source.verification.merkle_root}</code></dd></div>
                    <div><dt>Fabric record fingerprint</dt><dd><code>{source.verification.fabric_state_sha256}</code></dd></div>
                  </>}
                </dl>
              </>}
            </article>;
          })}
        </div>}
      </aside>}
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
