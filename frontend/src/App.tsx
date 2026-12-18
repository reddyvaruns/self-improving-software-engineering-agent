import React, { Component, FormEvent, useCallback, useEffect, useState } from 'react'
import {
  Activity, ArrowRight, BookOpen, Check, ChevronRight, CircleAlert, Code2, Command,
  FileCode2, FolderKanban, HeartPulse, LayoutDashboard, LoaderCircle, LogOut,
  Moon, Plus, RefreshCw, Search, Settings, ShieldCheck, Sun, Terminal, UserRound,
  X,
} from 'lucide-react'
import { api, API_ROOT, taskSocketUrl } from './api'

type User = { id: string; email: string; full_name: string; role: string }
type Project = { id: string; name: string; description: string; created_at: string }
type Task = { id: string; project_id: string; title: string; description: string; status: string; plan: { step: string; status: string }[]; result: string; created_at: string }
type Event = { id: number; kind: string; message: string; created_at?: string }
type Notice = { kind: 'success' | 'error'; text: string }
type Page = 'dashboard' | 'projects' | 'workspace' | 'approvals' | 'memory' | 'analytics' | 'activity' | 'healthcare' | 'settings'

class ErrorBoundary extends Component<{ children: React.ReactNode }, { error: boolean }> {
  state = { error: false }
  static getDerivedStateFromError() { return { error: true } }
  render() {
    if (this.state.error) return <main className="fatal"><CircleAlert /><h1>Workspace could not render</h1><p>Reload the page to try again.</p><button onClick={() => location.reload()}>Reload</button></main>
    return this.props.children
  }
}

function App() {
  const [token, setToken] = useState(() => localStorage.getItem('forge_token') || '')
  const [user, setUser] = useState<User | null>(null)
  const [page, setPage] = useState<Page>('dashboard')
  const [projectId, setProjectId] = useState('')
  const [taskId, setTaskId] = useState('')
  const [notice, setNotice] = useState<Notice | null>(null)
  const [dark, setDark] = useState(() => localStorage.getItem('forge_theme') !== 'light')
  const [loadingUser, setLoadingUser] = useState(Boolean(token))

  const notify = useCallback((text: string, kind: Notice['kind'] = 'success') => {
    setNotice({ text, kind }); window.setTimeout(() => setNotice(null), 4200)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('forge_theme', dark ? 'dark' : 'light')
  }, [dark])

  useEffect(() => {
    if (!token) { setUser(null); setLoadingUser(false); return }
    setLoadingUser(true)
    api<User>('/auth/me', token).then(setUser).catch(() => {
      localStorage.removeItem('forge_token'); setToken(''); setUser(null)
    }).finally(() => setLoadingUser(false))
  }, [token])

  function signIn(value: string) { localStorage.setItem('forge_token', value); setToken(value) }
  function signOut() { localStorage.removeItem('forge_token'); setToken(''); setUser(null); setPage('dashboard'); notify('Signed out') }

  if (!token) return <ErrorBoundary><AuthScreen onSignIn={signIn} notify={notify} /></ErrorBoundary>
  if (loadingUser || !user) return <div className="center-loader"><LoaderCircle className="spin" /> Loading your workspace…</div>

  const nav: { id: Page; label: string; icon: React.ElementType; group: string }[] = [
    { id: 'dashboard', label: 'Overview', icon: LayoutDashboard, group: 'Workspace' },
    { id: 'projects', label: 'Projects', icon: FolderKanban, group: 'Workspace' },
    { id: 'workspace', label: 'Agent workspace', icon: Terminal, group: 'Workspace' },
    { id: 'approvals', label: 'Approvals', icon: ShieldCheck, group: 'Governance' },
    { id: 'memory', label: 'Memory', icon: BookOpen, group: 'Governance' },
    { id: 'analytics', label: 'Analytics', icon: Activity, group: 'Insights' },
    { id: 'activity', label: 'Audit log', icon: FileCode2, group: 'Insights' },
    { id: 'healthcare', label: 'Healthcare demo', icon: HeartPulse, group: 'Demo' },
    { id: 'settings', label: 'Settings', icon: Settings, group: 'System' },
  ]
  const groups = [...new Set(nav.map(item => item.group))]

  return <ErrorBoundary>
    <div className="app-frame">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark"><Command size={17} /></span><span>forge<span className="brand-dot">.</span></span><span className="brand-tag">ENGINEERING AGENT</span></div>
        <div className="project-switch"><div className="project-avatar">{projectId ? 'P' : '⌘'}</div><div><strong>{projectId ? 'Selected project' : 'All projects'}</strong><small>Local workspace</small></div><ChevronRight size={15} /></div>
        <nav aria-label="Main navigation">
          {groups.map(group => <div className="nav-group" key={group}><div className="nav-label">{group}</div>{nav.filter(item => item.group === group).map(item => {
            const Icon = item.icon
            return <button key={item.id} className={`nav-link ${page === item.id ? 'active' : ''}`} onClick={() => setPage(item.id)}><Icon size={17} /><span>{item.label}</span>{item.id === 'approvals' && <span className="nav-pip" />}</button>
          })}</div>)}
        </nav>
        <div className="sidebar-bottom"><div className="system-state"><span className="status-dot amber" /><span>Local services</span><button className="icon-button tiny" title="Open service status" onClick={() => setPage('settings')}><RefreshCw size={13} /></button></div><div className="account-row"><div className="user-avatar">{user.full_name.slice(0, 1).toUpperCase()}</div><div className="account-text"><strong>{user.full_name}</strong><small>{user.role}</small></div><button className="icon-button" aria-label="Sign out" onClick={signOut}><LogOut size={16} /></button></div></div>
      </aside>
      <main className="main-area">
        <header className="topbar"><div className="breadcrumbs"><span>Forge</span><ChevronRight size={14} /><strong>{nav.find(item => item.id === page)?.label}</strong></div><div className="top-actions"><span className="connection"><i className="status-dot green" /> API session</span><button className="icon-button" aria-label="Toggle theme" onClick={() => setDark(!dark)}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button><div className="user-avatar mini">{user.full_name.slice(0, 1).toUpperCase()}</div></div></header>
        <div className="page-content">
          {page === 'dashboard' && <Dashboard token={token} setPage={setPage} setProjectId={setProjectId} setTaskId={setTaskId} />}
          {page === 'projects' && <Projects token={token} onOpen={id => { setProjectId(id); setPage('workspace') }} notify={notify} />}
          {page === 'workspace' && <Workspace token={token} projectId={projectId} taskId={taskId} setProjectId={setProjectId} setTaskId={setTaskId} notify={notify} />}
          {page === 'approvals' && <Approvals token={token} notify={notify} />}
          {page === 'memory' && <Memory token={token} notify={notify} />}
          {page === 'analytics' && <Analytics token={token} />}
          {page === 'activity' && <Audit token={token} />}
          {page === 'healthcare' && <Healthcare token={token} role={user.role} notify={notify} />}
          {page === 'settings' && <SettingsPage token={token} />}
        </div>
      </main>
      {notice && <div role="status" className={`toast ${notice.kind}`}><span>{notice.kind === 'success' ? <Check size={17} /> : <CircleAlert size={17} />}</span>{notice.text}<button aria-label="Dismiss notification" onClick={() => setNotice(null)}><X size={15} /></button></div>}
    </div>
  </ErrorBoundary>
}

function AuthScreen({ onSignIn, notify }: { onSignIn: (token: string) => void; notify: (s: string, k?: Notice['kind']) => void }) {
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true)
    const data = new FormData(event.currentTarget)
    const email = String(data.get('email') || '')
    const password = String(data.get('password') || '')
    try {
      if (register) await api('/auth/register', undefined, { method: 'POST', body: JSON.stringify({ email, password, full_name: data.get('name') }) })
      const result = await api<{ access_token: string }>('/auth/login', undefined, { method: 'POST', body: JSON.stringify({ email, password }) })
      onSignIn(result.access_token)
    } catch (error) { notify(error instanceof Error ? error.message : 'Could not authenticate', 'error') }
    finally { setBusy(false) }
  }
  return <div className="auth-layout"><div className="auth-story"><div className="brand light-brand"><span className="brand-mark"><Command size={17} /></span><span>forge<span className="brand-dot">.</span></span></div><div className="story-content"><div className="eyebrow"><span className="status-dot green" /> ENGINEERING WORKSPACE</div><h1>Build with an agent<br /><em>you can trust.</em></h1><p>Plan, implement, test and review software changes with a persistent engineering agent and human approval built into the workflow.</p><div className="story-points"><span><Check size={15} /> Changes stay reviewable</span><span><Check size={15} /> Tests run in an isolated sandbox</span><span><Check size={15} /> Memory persists across tasks</span></div></div><div className="auth-foot">SELF-HOSTED · HUMAN APPROVAL · AUDITABLE</div></div><div className="auth-panel"><div className="auth-card"><div className="auth-icon"><Code2 size={21} /></div><div className="eyebrow">YOUR LOCAL WORKSPACE</div><h2>Engineering workspace</h2><p className="muted">{register ? 'Create your account to get started.' : 'Sign in to continue to Forge.'}</p><form onSubmit={submit} className="form-stack">{register && <label>Full name<input name="name" autoComplete="name" required maxLength={160} /></label>}<label>Email address<input name="email" type="email" autoComplete="email" required /></label><label>Password<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={register ? 12 : 1} /></label><button className="primary-button full" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : null}{register ? 'Create account' : 'Sign in'}<ArrowRight size={16} /></button></form><p className="auth-switch">{register ? 'Already have an account?' : 'New to this workspace?'} <button onClick={() => setRegister(!register)}>{register ? 'Sign in' : 'Create an account'}</button></p><div className="auth-note"><ShieldCheck size={15} /> First account registered becomes administrator.</div></div><div className="auth-copyright">Forge Engineering Agent <span>·</span> Local development environment</div></div></div>
}

function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description?: string; action?: React.ReactNode }) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</div>
}

function Dashboard({ token, setPage, setProjectId, setTaskId }: { token: string; setPage: (p: Page) => void; setProjectId: (id: string) => void; setTaskId: (id: string) => void }) {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/dashboard', token).then(setData).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="OVERVIEW" title="Good work starts here." description="A live view of your projects and agent activity." action={<button className="primary-button" onClick={() => setPage('projects')}><Plus size={16} /> New project</button>} />
    {error ? <ErrorState message={error} /> : !data ? <Loading /> : <>
      <div className="metric-grid"><Metric label="Projects" value={data.project_count} icon={<FolderKanban size={18} />} /><Metric label="Tasks" value={data.task_count} icon={<Activity size={18} />} /><Metric label="In progress" value={data.tasks_by_status?.running || data.tasks_by_status?.queued || 0} icon={<LoaderCircle size={18} />} /><Metric label="Awaiting review" value={data.tasks_by_status?.awaiting_approval || 0} icon={<ShieldCheck size={18} />} /></div>
      <div className="section-heading"><div><h2>Recent tasks</h2><p>Execution history from your projects</p></div><button className="text-button" onClick={() => setPage('workspace')}>Open workspace <ArrowRight size={15} /></button></div>
      <div className="panel table-panel">{data.recent_tasks?.length ? <div className="task-table">{data.recent_tasks.map((task: Task) => <button key={task.id} className="task-row" onClick={() => { setProjectId(task.project_id); setTaskId(task.id); setPage('workspace') }}><div className="task-type-icon"><Code2 size={17} /></div><div className="task-info"><strong>{task.title}</strong><small>{new Date(task.created_at).toLocaleString()}</small></div><Status value={task.status} /><ChevronRight size={16} /></button>)}</div> : <Empty icon={<Activity size={22} />} title="No task history yet" text="Create a project and ask the agent to work on a task." action={<button className="secondary-button" onClick={() => setPage('projects')}>Explore projects</button>} />}</div>
      <div className="dashboard-bottom"><div className="panel info-panel"><div className="panel-icon"><ShieldCheck size={18} /></div><div><h3>Human approval stays in control</h3><p>Generated code changes are reviewed and approved before they are applied to your repository.</p><button className="text-button" onClick={() => setPage('approvals')}>Review requests <ArrowRight size={14} /></button></div></div><div className="panel info-panel"><div className="panel-icon lilac"><BookOpen size={18} /></div><div><h3>Memory carries lessons forward</h3><p>Search prior task memories and reuse relevant engineering context in new work.</p><button className="text-button" onClick={() => setPage('memory')}>Explore memory <ArrowRight size={14} /></button></div></div></div>
    </>}</>
}

function Metric({ label, value, icon }: { label: string; value: number; icon: React.ReactNode }) { return <div className="metric-card"><div className="metric-top"><span>{label}</span><i>{icon}</i></div><strong>{value ?? 0}</strong><div className="metric-foot"><span className="status-dot green" /> Live database value</div></div> }

function Projects({ token, onOpen, notify }: { token: string; onOpen: (id: string) => void; notify: (s: string, k?: Notice['kind']) => void }) {
  const [rows, setRows] = useState<Project[]>([])
  const [busy, setBusy] = useState(true)
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  const refresh = useCallback(() => { setBusy(true); api<Project[]>('/projects', token).then(setRows).catch(e => setError(e.message)).finally(() => setBusy(false)) }, [token])
  useEffect(refresh, [refresh])
  async function create(event: FormEvent<HTMLFormElement>) { event.preventDefault(); const form = new FormData(event.currentTarget); try { const p = await api<Project>('/projects', token, { method: 'POST', body: JSON.stringify({ name: form.get('name'), description: form.get('description') }) }); notify('Project created'); setShow(false); onOpen(p.id) } catch (e) { notify(e instanceof Error ? e.message : 'Could not create project', 'error') } }
  return <><PageHeading eyebrow="YOUR CODEBASES" title="Projects" description="Repositories connected to the engineering agent." action={<button className="primary-button" onClick={() => setShow(!show)}><Plus size={16} /> Create project</button>} />
    {show && <form className="panel create-project form-inline" onSubmit={create}><label>Project name<input name="name" required maxLength={160} placeholder="e.g. Payments API" /></label><label>Description<input name="description" maxLength={8000} placeholder="What does this project do?" /></label><button className="primary-button"><Plus size={16} /> Create</button></form>}
    {error ? <ErrorState message={error} /> : busy ? <Loading /> : rows.length ? <div className="project-grid">{rows.map(p => <button className="panel project-card" key={p.id} onClick={() => onOpen(p.id)}><div className="project-card-top"><div className="project-icon"><FolderKanban size={19} /></div><span className="project-arrow"><ArrowRight size={16} /></span></div><h3>{p.name}</h3><p>{p.description || 'No description added yet.'}</p><div className="project-meta"><span><FileCode2 size={14} /> Repository workspace</span><span>{new Date(p.created_at).toLocaleDateString()}</span></div></button>)}</div> : <div className="panel"><Empty icon={<FolderKanban size={22} />} title="Create your first project" text="Projects provide an isolated repository for agent tasks and code review." action={<button className="primary-button" onClick={() => setShow(true)}><Plus size={16} /> Create project</button>} /></div>}</>
}

function Workspace({ token, projectId, taskId, setProjectId, setTaskId, notify }: { token: string; projectId: string; taskId: string; setProjectId: (id: string) => void; setTaskId: (id: string) => void; notify: (s: string, k?: Notice['kind']) => void }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [files, setFiles] = useState<{ path: string; size: number }[]>([])
  const [selectedFile, setSelectedFile] = useState<{ path: string; content: string } | null>(null)
  const [tasks, setTasks] = useState<Task[]>([])
  const [task, setTask] = useState<Task | null>(null)
  const [events, setEvents] = useState<Event[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { api<Project[]>('/projects', token).then(setProjects).catch(e => setError(e.message)) }, [token])
  useEffect(() => {
    if (!projectId) { setProject(null); return }
    api<Project>(`/projects/${projectId}`, token).then(setProject).catch(e => setError(e.message))
    api<{ files: typeof files }>(`/projects/${projectId}/repository/files`, token).then(x => setFiles(x.files)).catch(e => setError(e.message))
    api<Task[]>(`/projects/${projectId}/tasks`, token).then(setTasks).catch(() => setTasks([]))
  }, [projectId, token])
  useEffect(() => {
    if (!taskId) { setTask(null); setEvents([]); return }
    api<Task>(`/tasks/${taskId}`, token).then(setTask).catch(e => setError(e.message))
    api<Event[]>(`/tasks/${taskId}/events`, token).then(setEvents).catch(e => setError(e.message))
    const socket = new WebSocket(taskSocketUrl(taskId))
    socket.onopen = () => socket.send(JSON.stringify({ access_token: token }))
    socket.onmessage = event => {
      const data = JSON.parse(event.data)
      if (data.kind === 'status' && data.status) api<Task>(`/tasks/${taskId}`, token).then(setTask)
      else if (data.id) { setEvents(previous => previous.some(row => row.id === data.id) ? previous : [...previous, data]); api<Task>(`/tasks/${taskId}`, token).then(setTask) }
    }
    return () => socket.close()
  }, [taskId, token])
  async function submitTask(event: FormEvent<HTMLFormElement>) { event.preventDefault(); if (!projectId) return; const form = event.currentTarget; const data = new FormData(form); setBusy(true); try { const created = await api<Task>(`/projects/${projectId}/tasks`, token, { method: 'POST', body: JSON.stringify({ title: data.get('title'), description: data.get('description') }) }); setTasks(previous => [created, ...previous]); setTaskId(created.id); setTask(created); notify('Task queued for agent analysis'); form.reset() } catch (e) { notify(e instanceof Error ? e.message : 'Could not create task', 'error') } finally { setBusy(false) } }
  async function selectFile(path: string) { try { setSelectedFile(await api<{ path: string; content: string }>(`/projects/${projectId}/repository/file?path=${encodeURIComponent(path)}`, token)) } catch (e) { notify(e instanceof Error ? e.message : 'Could not read file', 'error') } }
  return <><PageHeading eyebrow="AGENT WORKSPACE" title="Work with your agent" description="Task planning, repository context and execution events in one place." />{error && <div className="inline-error"><CircleAlert size={16} />{error}</div>}
    <div className="workspace-toolbar"><label className="select-label">Project<select value={projectId} onChange={e => { setProjectId(e.target.value); setTaskId(''); setSelectedFile(null) }}><option value="">Choose a project…</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>{project && <div className="workspace-repo"><span className="status-dot green" /> {project.name} <span>/ local repository</span></div>}</div>
    {!projectId ? <div className="panel"><Empty icon={<Command size={22} />} title="Choose a project to begin" text="Create a project first, then describe the engineering task you want the agent to handle." /></div> : <div className="workspace-grid">
      <div className="workspace-left"><form className="panel task-composer" onSubmit={submitTask}><div className="panel-head"><div><div className="eyebrow">NEW TASK</div><h2>Describe the work</h2></div><span className="mini-chip"><span className="status-dot green" /> Agent ready</span></div><label>Task title<input name="title" required maxLength={240} placeholder="Fix duplicate appointment booking" /></label><label>Requirements<textarea name="description" required rows={5} maxLength={20000} placeholder="Describe expected behavior, constraints and how to verify the change…" /></label><div className="composer-foot"><span><ShieldCheck size={14} /> Changes require approval</span><button className="primary-button" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <ArrowRight size={16} />} Start task</button></div></form>
        <div className="panel task-history"><div className="section-heading compact"><div><h2>Task history</h2><p>Saved against this project</p></div></div>{tasks.length ? tasks.map(t => <button key={t.id} className={`history-row ${taskId === t.id ? 'selected' : ''}`} onClick={() => setTaskId(t.id)}><span className="history-icon"><Code2 size={15} /></span><span className="history-title"><b>{t.title}</b><small>{new Date(t.created_at).toLocaleString()}</small></span><Status value={t.status} /></button>) : <div className="small-empty">No tasks recorded for this project yet.</div>}</div>
      </div>
      <div className="workspace-right"><div className="panel execution-panel"><div className="panel-head"><div><div className="eyebrow">LIVE EXECUTION</div><h2>{task?.title || 'Select a task'}</h2></div>{task && <Status value={task.status} />}</div>{task ? <><p className="task-description">{task.description}</p>{task.plan?.length > 0 && <div className="plan-list"><h3>Execution plan</h3>{task.plan.map((item, index) => <div key={index} className="plan-item"><span>{String(index + 1).padStart(2, '0')}</span>{item.step}</div>)}</div>}<div className="timeline"><h3>Agent activity</h3>{events.length ? events.map(row => <div key={row.id} className="timeline-row"><span className="timeline-dot" /><div><b>{row.kind.replaceAll('_', ' ')}</b><p>{row.message}</p><small>{row.created_at ? new Date(row.created_at).toLocaleTimeString() : 'just now'}</small></div></div>) : <div className="small-empty">Waiting for execution events…</div>}</div>{task.result && <div className="agent-report"><h3>Final report</h3><p>{task.result}</p></div>}</> : <Empty icon={<Activity size={20} />} title="Execution details appear here" text="Create or select a task to see its plan, live events, test result and final report." />}</div>
        <div className="panel repo-panel"><div className="panel-head"><div><div className="eyebrow">REPOSITORY EXPLORER</div><h2>Project files</h2></div><span className="count-chip">{files.length}</span></div><div className="file-list">{files.length ? files.slice(0, 80).map(file => <button className={`file-row ${selectedFile?.path === file.path ? 'chosen' : ''}`} key={file.path} onClick={() => selectFile(file.path)}><FileCode2 size={15} /><span>{file.path}</span><small>{formatBytes(file.size)}</small></button>) : <div className="small-empty">This project directory has no files yet.</div>}</div>{selectedFile && <div className="code-preview"><div className="code-title"><span><Code2 size={14} /> {selectedFile.path}</span><button className="icon-button tiny" aria-label="Close file preview" onClick={() => setSelectedFile(null)}><X size={14} /></button></div><pre>{selectedFile.content}</pre></div>}</div></div>
    </div>}</>
}

function Approvals({ token, notify }: { token: string; notify: (s: string, k?: Notice['kind']) => void }) {
  const [rows, setRows] = useState<any[]>([])
  const [busy, setBusy] = useState(true)
  const refresh = useCallback(() => { setBusy(true); api<any[]>('/approvals?pending_only=false', token).then(setRows).catch(e => notify(e.message, 'error')).finally(() => setBusy(false)) }, [token, notify])
  useEffect(refresh, [refresh])
  async function decide(id: string, decision: string) { try { await api(`/approvals/${id}/decision`, token, { method: 'POST', body: JSON.stringify({ decision, note: '' }) }); notify(decision === 'approved' ? 'Changes approved and applied' : 'Changes rejected'); refresh() } catch (e) { notify(e instanceof Error ? e.message : 'Decision failed', 'error') } }
  return <><PageHeading eyebrow="HUMAN GOVERNANCE" title="Approval center" description="Review every generated change before it is applied to a project." />{busy ? <Loading /> : rows.length ? <div className="approval-list">{rows.map(row => <article className="panel approval-card" key={row.id}><div className="approval-top"><div className="approval-icon"><ShieldCheck size={18} /></div><div className="approval-title"><h2>{row.action.replaceAll('_', ' ')}</h2><p>Task {row.task_id} · {new Date(row.created_at).toLocaleString()}</p></div><Status value={row.decision} /></div>{row.details?.diff && <pre className="diff-view">{row.details.diff}</pre>}{row.details?.tests && <div className="test-result"><Terminal size={15} />Sandbox tests: {row.details.tests.available ? row.details.tests.passed ? 'passed' : 'failed' : 'unavailable'}<span>{row.details.tests.output?.slice(0, 1000)}</span></div>}{row.decision === 'pending' && <div className="approval-actions"><button className="danger-button" onClick={() => decide(row.id, 'rejected')}><X size={15} /> Reject</button><button className="primary-button" onClick={() => decide(row.id, 'approved')}><Check size={15} /> Approve and apply</button></div>}</article>)}</div> : <div className="panel"><Empty icon={<ShieldCheck size={22} />} title="No approval requests" text="Changes proposed by the agent will appear here for review." /></div>}</>
}

function Memory({ token, notify }: { token: string; notify: (s: string, k?: Notice['kind']) => void }) {
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<any[]>([])
  const [content, setContent] = useState('')
  const [type, setType] = useState('episodic')
  const [busy, setBusy] = useState(false)
  async function search(event: FormEvent) { event.preventDefault(); setBusy(true); try { const q = await api<any[]>(`/memory/search?query=${encodeURIComponent(query)}`, token); setRows(q) } catch (e) { notify(e instanceof Error ? e.message : 'Memory search failed', 'error') } finally { setBusy(false) } }
  async function save(event: FormEvent) { event.preventDefault(); try { await api('/memory', token, { method: 'POST', body: JSON.stringify({ content, memory_type: type }) }); setContent(''); notify('Memory saved') } catch (e) { notify(e instanceof Error ? e.message : 'Memory service is unavailable', 'error') } }
  return <><PageHeading eyebrow="PERSISTENT CONTEXT" title="Memory explorer" description="Search relevant lessons or add structured memories that can inform future tasks." /><div className="memory-grid"><form className="panel memory-search" onSubmit={search}><div className="panel-head"><div><div className="eyebrow">SEMANTIC RETRIEVAL</div><h2>Find relevant memory</h2></div><Search size={18} /></div><div className="search-field"><Search size={16} /><input aria-label="Search memories" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search by meaning, topic, or outcome" /><button className="primary-button" disabled={busy || !query.trim()}>{busy ? <LoaderCircle className="spin" size={15} /> : 'Search'}</button></div><div className="memory-results">{rows.map((r: any) => <article className="memory-result" key={r.id}><div className="memory-result-head"><span className="mini-chip">{r.memory_type}</span><span>{Math.round(r.similarity * 100)}% similarity</span></div><p>{r.content}</p><small>{r.metadata?.project_id ? `Project ${r.metadata.project_id}` : 'User memory'}</small></article>)}{!rows.length && <div className="small-empty">Search results from the configured vector store will appear here.</div>}</div></form><form className="panel memory-create" onSubmit={save}><div className="eyebrow">ADD MEMORY</div><h2>Save a useful lesson</h2><p className="muted">Memory is stored against your account and indexed for later retrieval.</p><label>Memory type<select value={type} onChange={e => setType(e.target.value)}><option value="working">Working</option><option value="episodic">Episodic</option><option value="semantic">Semantic</option><option value="procedural">Procedural</option></select></label><label>Lesson<textarea rows={7} required maxLength={10000} value={content} onChange={e => setContent(e.target.value)} placeholder="Describe a useful engineering decision, fix, or process…" /></label><button className="secondary-button full"><BookOpen size={15} /> Save memory</button></form></div></>
}

function Analytics({ token }: { token: string }) {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/analytics/performance', token).then(setData).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="ENGINEERING METRICS" title="Performance analytics" description="Task completion and actual test-run history from the database." />{error ? <ErrorState message={error} /> : !data ? <Loading /> : <><div className="panel chart-panel"><div className="section-heading"><div><h2>Task outcomes</h2><p>Persisted task status totals</p></div></div>{Object.keys(data.tasks_by_status || {}).length ? <div className="bar-chart">{Object.entries(data.tasks_by_status).map(([label, value]: any) => <div className="bar-row" key={label}><span>{label.replaceAll('_', ' ')}</span><div><i style={{ width: `${Math.max(3, Math.min(100, value * 12))}%` }} /></div><b>{value}</b></div>)}</div> : <div className="small-empty">Task metrics will appear after agent sessions run.</div>}</div><div className="panel chart-panel"><div className="section-heading"><div><h2>Recent test runs</h2><p>Docker sandbox results saved by task</p></div></div>{data.test_runs.length ? data.test_runs.map((x: any, i: number) => <div className="test-row" key={i}><Status value={x.status} /><span>{x.exit_code === null ? 'No exit code' : `Exit ${x.exit_code}`}</span><span>{x.duration_seconds}s</span><small>{new Date(x.created_at).toLocaleString()}</small></div>) : <div className="small-empty">No sandbox test runs are recorded yet.</div>}</div></>}</>
}

function Audit({ token }: { token: string }) {
  const [rows, setRows] = useState<any[]>([])
  const [error, setError] = useState('')
  useEffect(() => { api<any[]>('/audit', token).then(setRows).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="TRACEABILITY" title="Activity and audit log" description="Administrative audit events recorded by the backend." />{error ? <ErrorState message={error} /> : !rows ? <Loading /> : <div className="panel audit-list">{rows.length ? rows.map(row => <div className="audit-row" key={row.id}><span className="audit-symbol"><Activity size={15} /></span><div><b>{row.action.replaceAll('_', ' ')}</b><small>{row.entity_type} · {row.entity_id} · actor {row.actor_id || 'system'}</small></div><time>{new Date(row.created_at).toLocaleString()}</time></div>) : <Empty icon={<Activity size={21} />} title="No audit events" text="Actions will be recorded here as the system is used." />}</div>}</>
}

function Healthcare({ token, role, notify }: { token: string; role: string; notify: (s: string, k?: Notice['kind']) => void }) {
  const [enabled, setEnabled] = useState(false)
  const [patients, setPatients] = useState<any[]>([])
  const [doctors, setDoctors] = useState<any[]>([])
  const [appointments, setAppointments] = useState<any[]>([])
  const [age, setAge] = useState('')
  const [doctorName, setDoctorName] = useState('')
  const [specialty, setSpecialty] = useState('')
  const [patientId, setPatientId] = useState('')
  const [doctorId, setDoctorId] = useState('')
  const [startsAt, setStartsAt] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(async () => { const status = await api<any>('/healthcare-demo'); setEnabled(status.enabled); if (status.enabled) { const [p, d, a] = await Promise.all([api<any[]>('/healthcare/patients', token), api<any[]>('/healthcare/doctors', token), api<any[]>('/healthcare/appointments', token)]); setPatients(p); setDoctors(d); setAppointments(a) } }, [token])
  useEffect(() => { load().catch(e => notify(e.message, 'error')) }, [load, notify])
  async function addPatient(event: FormEvent) { event.preventDefault(); setBusy(true); try { await api('/healthcare/patients', token, { method: 'POST', body: JSON.stringify({ display_name: `SYNTHETIC-${Math.random().toString(36).slice(2, 8).toUpperCase()}`, age: Number(age) }) }); setAge(''); await load(); notify('Synthetic patient added') } catch (e) { notify(e instanceof Error ? e.message : 'Could not add patient', 'error') } finally { setBusy(false) } }
  async function addDoctor(event: FormEvent) { event.preventDefault(); try { await api('/healthcare/doctors', token, { method: 'POST', body: JSON.stringify({ display_name: `SYNTHETIC-${doctorName.replace(/[^A-Za-z0-9]/g, '').toUpperCase()}`, specialty }) }); setDoctorName(''); setSpecialty(''); await load(); notify('Synthetic doctor added') } catch (e) { notify(e instanceof Error ? e.message : 'Could not add doctor', 'error') } }
  async function book(event: FormEvent) { event.preventDefault(); if (!patientId || !doctorId || !startsAt) return; const instant = new Date(startsAt).toISOString(); try { const availability = await api<{ available: boolean }>(`/healthcare/appointments/availability?doctor_id=${encodeURIComponent(doctorId)}&starts_at=${encodeURIComponent(instant)}`, token); if (!availability.available) { notify('That appointment slot is already booked', 'error'); return } await api('/healthcare/appointments', token, { method: 'POST', body: JSON.stringify({ patient_id: patientId, doctor_id: doctorId, starts_at: instant }) }); await load(); notify('Synthetic appointment booked') } catch (e) { notify(e instanceof Error ? e.message : 'Could not book appointment', 'error') } }
  async function cancel(id: string) { try { await api(`/healthcare/appointments/${id}`, token, { method: 'DELETE' }); await load(); notify('Appointment cancelled') } catch (e) { notify(e instanceof Error ? e.message : 'Could not cancel appointment', 'error') } }
  async function seed() { try { await api('/healthcare/seed', token, { method: 'POST' }); await load(); notify('Synthetic demo records added') } catch (e) { notify(e instanceof Error ? e.message : 'Could not seed demo', 'error') } }
  return <><PageHeading eyebrow="EDUCATIONAL DEMONSTRATION" title="Synthetic healthcare demo" description="A small, synthetic-data-only domain for testing access control and scheduling behavior." />{!enabled ? <div className="panel"><Empty icon={<HeartPulse size={23} />} title="Demo is disabled" text="Enable HEALTHCARE_DEMO_ENABLED and USE_SYNTHETIC_PATIENT_DATA in local environment configuration. Real patient data must remain disabled." /></div> : <><div className="demo-banner"><ShieldCheck size={17} /><div><b>Synthetic educational environment only</b><span>No real patient data. Not clinically validated. No diagnosis or treatment recommendations.</span></div>{role === 'admin' && <button className="secondary-button" onClick={seed}>Load synthetic records</button>}</div><div className="demo-grid"><form className="panel memory-create" onSubmit={addPatient}><div className="eyebrow">PATIENT REGISTRATION</div><h2>Add synthetic patient</h2><label>Age<input type="number" min={0} max={120} value={age} onChange={e => setAge(e.target.value)} required /></label><button className="primary-button" disabled={busy}><Plus size={15} /> Register</button></form><div className="panel"><div className="panel-head"><div><div className="eyebrow">SYNTHETIC RECORDS</div><h2>Patients</h2></div><span className="count-chip">{patients.length}</span></div>{patients.map(p => <div className="simple-row" key={p.id}><UserRound size={16} /><b>{p.display_name}</b><span>Age {p.age}</span></div>)}</div><div className="panel"><div className="panel-head"><div><div className="eyebrow">PROVIDER DIRECTORY</div><h2>Doctors</h2></div><span className="count-chip">{doctors.length}</span></div>{doctors.map(d => <div className="simple-row" key={d.id}><UserRound size={16} /><b>{d.display_name}</b><span>{d.specialty}</span></div>)}{role === 'admin' || role === 'reviewer' ? <form className="doctor-form" onSubmit={addDoctor}><input aria-label="Synthetic doctor label" value={doctorName} onChange={e => setDoctorName(e.target.value)} placeholder="Doctor label" required /><input aria-label="Specialty" value={specialty} onChange={e => setSpecialty(e.target.value)} placeholder="Specialty" required /><button className="secondary-button">Add doctor</button></form> : null}{!doctors.length && role !== 'admin' && role !== 'reviewer' && <div className="small-empty">A reviewer or admin can add synthetic doctors.</div>}</div></div><div className="panel appointment-panel"><div className="panel-head"><div><div className="eyebrow">SCHEDULING</div><h2>Appointments</h2></div><span className="count-chip">{appointments.length}</span></div><form className="appointment-form" onSubmit={book}><label>Patient<select value={patientId} onChange={e => setPatientId(e.target.value)} required><option value="">Select synthetic patient</option>{patients.map(p => <option key={p.id} value={p.id}>{p.display_name}</option>)}</select></label><label>Doctor<select value={doctorId} onChange={e => setDoctorId(e.target.value)} required><option value="">Select doctor</option>{doctors.map(d => <option key={d.id} value={d.id}>{d.display_name} · {d.specialty}</option>)}</select></label><label>Start time<input type="datetime-local" value={startsAt} onChange={e => setStartsAt(e.target.value)} required /></label><button className="primary-button"><Plus size={15} /> Check and book</button></form>{appointments.map(a => <div className="simple-row appointment-row" key={a.id}><HeartPulse size={15} /><b>{patients.find(p => p.id === a.patient_id)?.display_name || 'Synthetic patient'}</b><span>{new Date(a.starts_at).toLocaleString()}</span><Status value={a.status} />{a.status === 'booked' && <button className="text-button" onClick={() => cancel(a.id)}>Cancel</button>}</div>)}</div></>}</>
}

function SettingsPage({ token }: { token: string }) {
  const [provider, setProvider] = useState<any>(null)
  const [health, setHealth] = useState<any>(null)
  useEffect(() => { api('/settings/provider', token).then(setProvider).catch(() => setProvider({ provider: 'Unavailable', model: '—', api_key_configured: false })); fetch(`${API_ROOT}/health/ready`).then(r => r.json()).then(setHealth).catch(() => setHealth({ status: 'unreachable', checks: {} })) }, [token])
  return <><PageHeading eyebrow="SYSTEM CONFIGURATION" title="Settings" description="Provider configuration is read from environment and secrets are never returned." /><div className="settings-grid"><div className="panel settings-card"><div className="panel-icon"><Command size={18} /></div><h2>Model provider</h2><div className="setting-row"><span>Provider</span><b>{provider?.provider || 'Loading…'}</b></div><div className="setting-row"><span>Model</span><b>{provider?.model || 'Not configured'}</b></div><div className="setting-row"><span>API key</span><b>{provider?.api_key_configured ? 'Configured · hidden' : 'Missing'}</b></div><p className="hint">Provider credentials are configured in local environment. This interface never displays the key value.</p></div><div className="panel settings-card"><div className="panel-icon lilac"><Activity size={18} /></div><h2>Service health</h2><div className="setting-row"><span>Application</span><Status value={health?.status || 'checking'} /></div>{Object.entries(health?.checks || {}).map(([key, value]: any) => <div className="setting-row" key={key}><span>{key.replaceAll('_', ' ')}</span><Status value={value ? 'healthy' : 'unavailable'} /></div>)}<p className="hint">Readiness reflects live service checks; unavailable services block execution and persistent memory.</p></div></div></>
}

function Status({ value }: { value: string | boolean }) { const name = String(value); const good = ['completed', 'approved', 'passed', 'healthy', 'indexed'].includes(name) || value === true; const bad = ['failed', 'rejected', 'cancelled', 'unavailable'].includes(name) || value === false; return <span className={`status-pill ${good ? 'good' : bad ? 'bad' : 'pending'}`}><i />{name.replaceAll('_', ' ')}</span> }
function Empty({ icon, title, text, action }: { icon: React.ReactNode; title: string; text: string; action?: React.ReactNode }) { return <div className="empty-state"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{text}</p>{action}</div> }
function Loading() { return <div className="panel loading-state"><LoaderCircle className="spin" size={19} /> Loading live data…</div> }
function ErrorState({ message }: { message: string }) { return <div className="panel error-state"><CircleAlert size={19} /><div><b>Could not load this data</b><p>{message}</p></div></div> }
function formatBytes(value: number) { return value < 1024 ? `${value} B` : value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` }

export default App
