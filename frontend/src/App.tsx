import React, { Component, FormEvent, useCallback, useEffect, useState } from 'react'
import {
  Activity, ArrowRight, BookOpen, Check, ChevronRight, CircleAlert, Code2, Command,
  FileCode2, FolderKanban, HeartPulse, LayoutDashboard, LoaderCircle, LogOut, Trash2,
  Moon, Plus, RefreshCw, Search, Settings, ShieldCheck, Sun, Terminal, Upload, UserRound,
  X,
} from 'lucide-react'
import { api, API_ROOT, taskSocketUrl } from './api'

type User = { id: string; email: string; full_name: string; role: string }
type Project = { id: string; name: string; description: string; created_at: string }
type Task = { id: string; project_id: string; title: string; description: string; status: string; plan: { step: string; status: string }[]; result: string; created_at: string }
type Event = { id: number; kind: string; message: string; created_at?: string }
type Notice = { kind: 'success' | 'error'; text: string }
type EngineeringPrompt = { title: string; description: string }
type ServiceStatus = 'checking' | 'ready' | 'degraded' | 'unreachable'
type Page = 'dashboard' | 'projects' | 'workspace' | 'approvals' | 'memory' | 'analytics' | 'activity' | 'healthcare' | 'settings' | 'observations' | 'agentPerformance' | 'selfImprovement'

const healthcarePrompts: EngineeringPrompt[] = [
  { title: 'Validate synthetic patient registration', description: 'Review this healthcare application patient registration flow. Validate input boundaries and duplicate handling, add automated tests using synthetic fixtures, and verify behavior in the isolated sandbox. Do not add clinical decision logic.' },
  { title: 'Prevent conflicting appointment bookings', description: 'Inspect appointment scheduling for concurrency and time-zone edge cases. Ensure two requests cannot book the same doctor and start time, add regression tests, and verify the change in the isolated sandbox.' },
  { title: 'Improve medical report generation software', description: 'Review this healthcare application medical report generation module as a software engineering task. Improve input validation, access checks, and deterministic formatting; add tests using synthetic fixtures only. Do not generate clinical advice or use real patient data.' },
]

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
  const [workspacePrompt, setWorkspacePrompt] = useState<EngineeringPrompt | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [dark, setDark] = useState(() => localStorage.getItem('forge_theme') !== 'light')
  const [loadingUser, setLoadingUser] = useState(Boolean(token))
  const [serviceStatus, setServiceStatus] = useState<ServiceStatus>('checking')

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

  useEffect(() => {
    if (!token) { setServiceStatus('checking'); return }
    let active = true
    const check = () => {
      fetch(`${API_ROOT}/health/ready`)
        .then(async response => {
          if (!response.ok && response.status !== 503) throw new Error('Health check failed')
          return response.json()
        })
        .then(data => {
          if (active) setServiceStatus(data.status === 'ready' ? 'ready' : 'degraded')
        })
        .catch(() => { if (active) setServiceStatus('unreachable') })
    }
    check()
    const interval = window.setInterval(check, 15000)
    return () => { active = false; window.clearInterval(interval) }
  }, [token])

  function signIn(value: string) { localStorage.setItem('forge_token', value); setToken(value) }
  function signOut() { const activeToken = token; localStorage.removeItem('forge_token'); setToken(''); setUser(null); setPage('dashboard'); api('/auth/logout', activeToken, { method: 'POST' }).then(() => notify('Signed out')).catch(() => notify('Signed out locally; server revocation could not be confirmed', 'error')) }

  if (!token) return (
  <ErrorBoundary>
    <>
      <AuthScreen onSignIn={signIn} notify={notify} />
      {notice && (
        <div role="status" className={`toast ${notice.kind}`}>
          <span>
            {notice.kind === 'success'
              ? <Check size={17} />
              : <CircleAlert size={17} />}
          </span>
          {notice.text}
          <button
            aria-label="Dismiss notification"
            onClick={() => setNotice(null)}
          >
            <X size={15} />
          </button>
        </div>
      )}
    </>
  </ErrorBoundary>
)
  if (loadingUser || !user) return <div className="center-loader"><LoaderCircle className="spin" /> Loading your workspace…</div>

  const nav: { id: Page; label: string; icon: React.ElementType; group: string }[] = [
    { id: 'dashboard', label: 'Overview', icon: LayoutDashboard, group: 'Healthcare engineering' },
    { id: 'projects', label: 'Healthcare Projects', icon: FolderKanban, group: 'Healthcare engineering' },
    { id: 'workspace', label: 'AI Engineering Agent', icon: Terminal, group: 'Healthcare engineering' },
    { id: 'approvals', label: 'Code Approvals', icon: ShieldCheck, group: 'Governance' },
    { id: 'memory', label: 'Engineering Memory', icon: BookOpen, group: 'Governance' },
    { id: 'analytics', label: 'Engineering analytics', icon: Activity, group: 'Insights' },
    { id: 'activity', label: 'Engineering audit', icon: FileCode2, group: 'Insights' },
    { id: 'observations', label: 'Workflow observations', icon: CircleAlert, group: 'Self-improvement' },
    { id: 'agentPerformance', label: 'Agent performance', icon: Activity, group: 'Self-improvement' },
    { id: 'selfImprovement', label: 'Improvement lifecycle', icon: RefreshCw, group: 'Self-improvement' },
    { id: 'healthcare', label: 'Synthetic workflows', icon: HeartPulse, group: 'Synthetic scenarios' },
    { id: 'settings', label: 'Agent settings', icon: Settings, group: 'System' },
  ]
  const groups = [...new Set(nav.map(item => item.group))]

  return <ErrorBoundary>
    <div className="app-frame">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark"><HeartPulse size={17} /></span><span>forge<span className="brand-dot">.</span>health</span><span className="brand-tag">HEALTH TECH</span></div>
        <div className="project-switch"><div className="project-avatar">{projectId ? 'P' : '⌘'}</div><div><strong>{projectId ? 'Selected project' : 'Healthcare projects'}</strong><small>Software workspaces</small></div><ChevronRight size={15} /></div>
        <nav aria-label="Main navigation">
          {groups.map(group => <div className="nav-group" key={group}><div className="nav-label">{group}</div>{nav.filter(item => item.group === group).map(item => {
            const Icon = item.icon
            return <button key={item.id} className={`nav-link ${page === item.id ? 'active' : ''}`} onClick={() => setPage(item.id)}><Icon size={17} /><span>{item.label}</span>{item.id === 'approvals' && <span className="nav-pip" />}</button>
          })}</div>)}
        </nav>
        <div className="sidebar-bottom"><div className="system-state"><span className={`status-dot ${serviceStatus === 'ready' ? 'green' : serviceStatus === 'checking' ? '' : 'amber'}`} /><span>{serviceStatus === 'ready' ? 'Services ready' : serviceStatus === 'degraded' ? 'Services degraded' : serviceStatus === 'unreachable' ? 'Services unreachable' : 'Checking services'}</span><button className="icon-button tiny" title="Open service status" onClick={() => setPage('settings')}><RefreshCw size={13} /></button></div><div className="account-row"><div className="user-avatar">{user.full_name.slice(0, 1).toUpperCase()}</div><div className="account-text"><strong>{user.full_name}</strong><small>{user.role.replaceAll('_', ' ')}</small></div><button className="icon-button" aria-label="Sign out" onClick={signOut}><LogOut size={16} /></button></div></div>
      </aside>
      <main className="main-area">
        <header className="topbar"><div className="breadcrumbs"><span>Forge HealthTech</span><ChevronRight size={14} /><strong>{nav.find(item => item.id === page)?.label}</strong></div><div className="top-actions"><span className="connection"><i className={`status-dot ${serviceStatus === 'ready' ? 'green' : serviceStatus === 'checking' ? '' : 'amber'}`} /> {serviceStatus === 'ready' ? 'Services ready' : serviceStatus === 'degraded' ? 'Services degraded' : serviceStatus === 'unreachable' ? 'Services unavailable' : 'Checking services'}</span><button className="icon-button" aria-label="Toggle theme" onClick={() => setDark(!dark)}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button><div className="user-avatar mini">{user.full_name.slice(0, 1).toUpperCase()}</div></div></header>
        <div className="page-content">
          {page === 'dashboard' && <Dashboard token={token} setPage={setPage} setProjectId={setProjectId} setTaskId={setTaskId} setWorkspacePrompt={setWorkspacePrompt} />}
          {page === 'projects' && <Projects token={token} onOpen={id => { setProjectId(id); setPage('workspace') }} notify={notify} />}
          {page === 'workspace' && <Workspace token={token} projectId={projectId} taskId={taskId} setProjectId={setProjectId} setTaskId={setTaskId} initialPrompt={workspacePrompt} clearInitialPrompt={() => setWorkspacePrompt(null)} notify={notify} />}
          {page === 'approvals' && <Approvals token={token} notify={notify} />}
          {page === 'memory' && <Memory token={token} notify={notify} />}
          {page === 'analytics' && <Analytics token={token} />}
          {page === 'activity' && <Audit token={token} />}
          {page === 'observations' && <ObservationsPage token={token} />}
          {page === 'agentPerformance' && <AgentPerformancePage token={token} />}
          {page === 'selfImprovement' && <SelfImprovementPage token={token} />}
          {page === 'healthcare' && <Healthcare token={token} setPage={setPage} setWorkspacePrompt={setWorkspacePrompt} notify={notify} />}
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
  return <div className="auth-layout"><div className="auth-story"><div className="brand light-brand"><span className="brand-mark"><HeartPulse size={17} /></span><span>forge<span className="brand-dot">.</span>health</span></div><div className="story-content"><div className="eyebrow"><span className="status-dot green" /> HEALTHCARE SOFTWARE ENGINEERING</div><h1>Build healthcare software<br /><em>you can verify.</em></h1><p>Analyze healthcare application code, test proposed fixes in an isolated sandbox, and keep the project owner in control.</p><div className="story-points"><span><Check size={15} /> Synthetic healthcare scenarios</span><span><Check size={15} /> Code changes tested in isolation</span><span><Check size={15} /> Explicit human approval</span></div></div><div className="auth-foot">SOFTWARE ENGINEERING · NOT CLINICAL CARE</div></div><div className="auth-panel"><div className="auth-card"><div className="auth-icon"><Code2 size={21} /></div><div className="eyebrow">HEALTHCARE SOFTWARE WORKSPACE</div><h2>Healthcare engineering agent</h2><p className="muted">{register ? 'Create your account to get started.' : 'Sign in to continue to Forge HealthTech.'}</p><form onSubmit={submit} className="form-stack">{register && <label>Full name<input name="name" autoComplete="name" required maxLength={160} /></label>}<label>Email address<input name="email" type="email" autoComplete="email" required /></label><label>Password<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={register ? 12 : 1} /></label><button className="primary-button full" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : null}{register ? 'Create account' : 'Sign in'}<ArrowRight size={16} /></button></form><p className="auth-switch">{register ? 'Already have an account?' : 'New to this workspace?'} <button onClick={() => setRegister(!register)}>{register ? 'Sign in' : 'Create an account'}</button></p><div className="auth-note"><ShieldCheck size={15} /> Every account has the same standard permissions.</div></div><div className="auth-copyright">Forge HealthTech <span>·</span> Local software engineering environment</div></div></div>
}

function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description?: string; action?: React.ReactNode }) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</div>
}

function Dashboard({ token, setPage, setProjectId, setTaskId, setWorkspacePrompt }: { token: string; setPage: (p: Page) => void; setProjectId: (id: string) => void; setTaskId: (id: string) => void; setWorkspacePrompt: (prompt: EngineeringPrompt) => void }) {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  const [pendingApprovals, setPendingApprovals] = useState<number | null>(null)
  useEffect(() => {
    api('/dashboard', token).then(setData).catch(e => setError(e.message))
    api<any[]>('/approvals?pending_only=true', token).then(rows => setPendingApprovals(rows.length)).catch(() => setPendingApprovals(null))
  }, [token])
  return <><PageHeading eyebrow="HEALTHCARE SOFTWARE ENGINEERING" title="Engineering overview" description="Live project and agent activity for healthcare application software. Forge analyzes and verifies code; it does not provide clinical care." action={<button className="primary-button" onClick={() => setPage('projects')}><Plus size={16} /> New healthcare project</button>} />
    {error ? <ErrorState message={error} /> : !data ? <Loading /> : <>
      <div className="metric-grid"><Metric label="Healthcare projects" value={data.project_count} icon={<FolderKanban size={18} />} foot="All project workspaces" /><Metric label="Active engineering tasks" value={(data.tasks_by_status?.running || 0) + (data.tasks_by_status?.queued || 0)} icon={<Activity size={18} />} /><Metric label="Tasks awaiting code review" value={data.tasks_by_status?.awaiting_approval || 0} icon={<Code2 size={18} />} /><Metric label="Pending approvals" value={pendingApprovals ?? '—'} icon={<ShieldCheck size={18} />} foot={pendingApprovals === null ? 'Approval count unavailable' : 'Live approval requests'} /></div>
      <div className="section-heading"><div><h2>Recent engineering activity</h2><p>Real task history from your healthcare software projects</p></div><button className="text-button" onClick={() => setPage('workspace')}>Open AI Engineering Agent <ArrowRight size={15} /></button></div>
      <div className="panel table-panel">{data.recent_tasks?.length ? <div className="task-table">{data.recent_tasks.map((task: Task) => <button key={task.id} className="task-row" onClick={() => { setProjectId(task.project_id); setTaskId(task.id); setPage('workspace') }}><div className="task-type-icon"><Code2 size={17} /></div><div className="task-info"><strong>{task.title}</strong><small>{new Date(task.created_at).toLocaleString()}</small></div><Status value={task.status} /><ChevronRight size={16} /></button>)}</div> : <Empty icon={<Activity size={22} />} title="No engineering activity yet" text="Create a healthcare software project, then ask the agent to review or improve its code." action={<button className="secondary-button" onClick={() => setPage('projects')}>Explore healthcare projects</button>} />}</div>
      <div className="section-heading modules-heading"><div><h2>Healthcare application modules</h2><p>Engineering scenarios use synthetic data and focus on software behavior, not medical decisions.</p></div></div>
      <div className="module-grid">{healthcarePrompts.map((prompt, index) => <article className="panel module-card" key={prompt.title}><div className="module-card-icon">{index === 0 ? <UserRound size={18} /> : index === 1 ? <HeartPulse size={18} /> : <FileCode2 size={18} />}</div><span className="module-type">{index < 2 ? 'SYNTHETIC WORKFLOW' : 'ENGINEERING SCENARIO'}</span><h3>{['Patient registration', 'Appointment scheduling', 'Medical report generation'][index]}</h3><p>{['Validate synthetic patient input and registration behavior.', 'Test booking conflicts, concurrency, and time-zone handling.', 'Improve report-generation software using synthetic fixtures; no clinical output is produced.'][index]}</p><button className="text-button" onClick={() => { if (index < 2) setPage('healthcare'); else { setWorkspacePrompt(prompt); setPage('workspace') } }}>{index < 2 ? 'Open synthetic demo' : 'Use task example'} <ArrowRight size={14} /></button></article>)}</div>
      <div className="dashboard-bottom"><div className="panel info-panel"><div className="panel-icon"><ShieldCheck size={18} /></div><div><h3>Code changes stay under human review</h3><p>Agent proposals are sandbox-tested and require an project owner before application.</p><button className="text-button" onClick={() => setPage('approvals')}>Open Code Approvals <ArrowRight size={14} /></button></div></div><div className="panel info-panel"><div className="panel-icon lilac"><BookOpen size={18} /></div><div><h3>Engineering Memory</h3><p>Search prior engineering lessons attached to your account and healthcare projects.</p><button className="text-button" onClick={() => setPage('memory')}>Explore memory <ArrowRight size={14} /></button></div></div></div>
    </>}</>
}

function Metric({ label, value, icon, foot = 'Live database value' }: { label: string; value: number | string; icon: React.ReactNode; foot?: string }) { return <div className="metric-card"><div className="metric-top"><span>{label}</span><i>{icon}</i></div><strong>{value}</strong><div className="metric-foot"><span className={`status-dot ${value === '—' ? 'amber' : 'green'}`} /> {foot}</div></div> }

function Projects({ token, onOpen, notify }: { token: string; onOpen: (id: string) => void; notify: (s: string, k?: Notice['kind']) => void }) {
  const [rows, setRows] = useState<Project[]>([])
  const [busy, setBusy] = useState(true)
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState('')
  const [uploading, setUploading] = useState('')
  const [editing, setEditing] = useState('')
  const [saving, setSaving] = useState('')
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editError, setEditError] = useState('')
  const refresh = useCallback(() => { setBusy(true); api<Project[]>('/projects', token).then(setRows).catch(e => setError(e.message)).finally(() => setBusy(false)) }, [token])
  useEffect(refresh, [refresh])
  async function create(event: FormEvent<HTMLFormElement>) { event.preventDefault(); const form = new FormData(event.currentTarget); try { const p = await api<Project>('/projects', token, { method: 'POST', body: JSON.stringify({ name: form.get('name'), description: form.get('description') }) }); notify('Project created'); setShow(false); onOpen(p.id) } catch (e) { notify(e instanceof Error ? e.message : 'Could not create project', 'error') } }
  function beginEdit(project: Project) {
    setEditing(project.id)
    setEditName(project.name)
    setEditDescription(project.description || '')
    setEditError('')
  }
  async function update(event: FormEvent<HTMLFormElement>, project: Project) {
    event.preventDefault()
    const name = editName.trim()
    const description = editDescription.trim()
    if (!name) { setEditError('Project name is required.'); return }
    if (name.length > 160) { setEditError('Project name must be 160 characters or fewer.'); return }
    if (description.length > 8000) { setEditError('Description must be 8000 characters or fewer.'); return }
    setEditError('')
    setSaving(project.id)
    try {
      const updated = await api<Project>(`/projects/${project.id}`, token, {
        method: 'PATCH', body: JSON.stringify({ name, description }),
      })
      setRows(current => current.map(row => row.id === project.id ? updated : row))
      setEditing('')
      notify('Project updated')
    } catch (e) {
      setEditError(e instanceof Error ? e.message : 'Could not update project')
    } finally { setSaving('') }
  }
  async function remove(project: Project) {
    if (!window.confirm(`Delete project “${project.name}”? This permanently removes its repository, tasks, approvals, and project data.`)) return
    setDeleting(project.id)
    try { await api<void>(`/projects/${project.id}`, token, { method: 'DELETE' }); notify(`Project “${project.name}” deleted`); await refresh() }
    catch (e) { notify(e instanceof Error ? e.message : 'Could not delete project', 'error') }
    finally { setDeleting('') }
  }
  async function uploadZip(project: Project, event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.zip')) {
      notify('Please select a .zip archive', 'error')
      return
    }
    if (file.size > 20 * 1024 * 1024) {
      notify('ZIP file exceeds the 20 MB upload limit', 'error')
      return
    }
    setUploading(project.id)
    try {
      const res = await api<{ uploaded_count: number; files: string[] }>(`/projects/${project.id}/repository/upload-zip`, token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/zip' },
        body: file,
      })
      notify(`Uploaded ${res.uploaded_count} file(s) into “${project.name}”`)
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Could not upload repository ZIP', 'error')
    } finally {
      setUploading('')
    }
  }
  return <><PageHeading eyebrow="HEALTHCARE CODEBASES" title="Healthcare Projects" description="Isolated repositories for healthcare application engineering, testing, and code review." action={<button className="primary-button" onClick={() => setShow(!show)}><Plus size={16} /> Create project</button>} />
    {show && <form className="panel create-project form-inline" onSubmit={create}><label>Project name<input name="name" required maxLength={160} placeholder="e.g. Patient scheduling service" /></label><label>Description<input name="description" maxLength={8000} placeholder="Healthcare software module and engineering scope" /></label><button className="primary-button"><Plus size={16} /> Create</button></form>}
    {error ? <ErrorState message={error} /> : busy ? <Loading /> : rows.length ? (
      <div className="project-grid">{rows.map(p => <article className="panel project-card" key={p.id}>
        <button className="project-open" onClick={() => onOpen(p.id)} aria-label={`Open ${p.name}`}>
          <div className="project-card-top"><div className="project-icon"><FolderKanban size={19} /></div><span className="project-arrow"><ArrowRight size={16} /></span></div>
          <h3>{p.name}</h3><p>{p.description || 'Healthcare application codebase.'}</p>
          <div className="project-meta"><span><FileCode2 size={14} /> Engineering workspace</span><span>{new Date(p.created_at).toLocaleDateString()}</span></div>
        </button>
        {editing === p.id ? <form className="create-project" aria-label={`Edit ${p.name}`} onSubmit={event => void update(event, p)}>
          <label>Project name<input aria-label="Project name" value={editName} onChange={event => setEditName(event.target.value)} maxLength={160} required /></label>
          <label>Description<input aria-label="Project description" value={editDescription} onChange={event => setEditDescription(event.target.value)} maxLength={8000} /></label>
          {editError && <div className="inline-error" role="alert">{editError}</div>}
          <div className="approval-actions">
            <button className="secondary-button" type="button" disabled={saving === p.id} onClick={() => { setEditing(''); setEditError('') }}>Cancel</button>
            <button className="primary-button" type="submit" disabled={saving === p.id}>{saving === p.id ? <><LoaderCircle className="spin" size={15} /> Saving?</> : 'Save changes'}</button>
          </div>
        </form> : <button className="secondary-button project-delete" disabled={!!saving || !!deleting || !!uploading} onClick={() => beginEdit(p)} aria-label={`Edit ${p.name}`}>Edit project</button>}
        <label className="secondary-button project-delete" aria-disabled={!!uploading || !!deleting || !!saving}>
          <Upload size={14} />{uploading === p.id ? 'Uploading…' : 'Upload Repository ZIP'}
          <input type="file" accept=".zip,application/zip" aria-label={`Upload Repository ZIP for ${p.name}`} disabled={!!uploading || !!deleting || !!saving} onChange={event => void uploadZip(p, event)} style={{ display: 'none' }} />
        </label>
        <button className="danger-button project-delete" disabled={!!deleting || !!saving || !!uploading} onClick={() => remove(p)} aria-label={`Delete ${p.name}`}><Trash2 size={14} />{deleting === p.id ? 'Deleting?' : 'Delete project'}</button>
      </article>)}</div>
    ) : <div className="panel"><Empty icon={<FolderKanban size={22} />} title="Create a healthcare software project" text="Connect an application codebase to analyze defects, generate tested changes, and review proposed fixes." action={<button className="primary-button" onClick={() => setShow(true)}><Plus size={16} /> Create healthcare project</button>} /></div>}</>
}

function Workspace({ token, projectId, taskId, setProjectId, setTaskId, initialPrompt, clearInitialPrompt, notify }: { token: string; projectId: string; taskId: string; setProjectId: (id: string) => void; setTaskId: (id: string) => void; initialPrompt: EngineeringPrompt | null; clearInitialPrompt: () => void; notify: (s: string, k?: Notice['kind']) => void }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [files, setFiles] = useState<{ path: string; size: number }[]>([])
  const [selectedFile, setSelectedFile] = useState<{ path: string; content: string } | null>(null)
  const [tasks, setTasks] = useState<Task[]>([])
  const [task, setTask] = useState<Task | null>(null)
  const [events, setEvents] = useState<Event[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [draftTitle, setDraftTitle] = useState('')
  const [draftDescription, setDraftDescription] = useState('')
  useEffect(() => {
    if (initialPrompt) {
      setDraftTitle(initialPrompt.title)
      setDraftDescription(initialPrompt.description)
    }
  }, [initialPrompt])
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
  async function submitTask(event: FormEvent<HTMLFormElement>) { event.preventDefault(); if (!projectId) return; setBusy(true); try { const created = await api<Task>(`/projects/${projectId}/tasks`, token, { method: 'POST', body: JSON.stringify({ title: draftTitle, description: draftDescription }) }); setTasks(previous => [created, ...previous]); setTaskId(created.id); setTask(created); notify('Engineering task queued for agent analysis'); setDraftTitle(''); setDraftDescription(''); clearInitialPrompt() } catch (e) { notify(e instanceof Error ? e.message : 'Could not create task', 'error') } finally { setBusy(false) } }
  async function selectFile(path: string) { try { setSelectedFile(await api<{ path: string; content: string }>(`/projects/${projectId}/repository/file?path=${encodeURIComponent(path)}`, token)) } catch (e) { notify(e instanceof Error ? e.message : 'Could not read file', 'error') } }
  return <><PageHeading eyebrow="HEALTHCARE SOFTWARE ENGINEERING" title="AI Engineering Agent" description="Analyze application code, generate changes, run isolated tests, and review every proposed fix before it is applied." />{error && <div className="inline-error"><CircleAlert size={16} />{error}</div>}
    <div className="workspace-toolbar"><label className="select-label">Project<select value={projectId} onChange={e => { setProjectId(e.target.value); setTaskId(''); setSelectedFile(null) }}><option value="">Choose a project…</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>{project && <div className="workspace-repo"><span className="status-dot green" /> {project.name} <span>/ local repository</span></div>}</div>
    {!projectId ? <div className="panel"><Empty icon={<Command size={22} />} title="Choose a healthcare project" text="Select an application codebase above, or create one under Healthcare Projects, before asking the agent to analyze or change its software." /></div> : <div className="workspace-grid">
      <div className="workspace-left"><form className="panel task-composer" onSubmit={submitTask}><div className="panel-head"><div><div className="eyebrow">NEW ENGINEERING TASK</div><h2>Describe the software change</h2></div><span className="mini-chip">Healthcare code task</span></div><div className="prompt-examples"><span>EXAMPLE SCENARIOS</span>{healthcarePrompts.map(prompt => <button type="button" key={prompt.title} onClick={() => { setDraftTitle(prompt.title); setDraftDescription(prompt.description) }}>{prompt.title}</button>)}</div><label>Task title<input name="title" value={draftTitle} onChange={event => setDraftTitle(event.target.value)} required maxLength={240} placeholder="Improve appointment scheduling validation" /></label><label>Requirements<textarea name="description" value={draftDescription} onChange={event => setDraftDescription(event.target.value)} required rows={5} maxLength={20000} placeholder="Describe healthcare software behavior, acceptance criteria, and tests using synthetic data…" /></label><div className="composer-foot"><span><ShieldCheck size={14} /> Sandbox tests and human approval required</span><button className="primary-button" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <ArrowRight size={16} />} Start task</button></div></form>
        <div className="panel task-history"><div className="section-heading compact"><div><h2>Engineering activity</h2><p>Task history for this project</p></div></div>{tasks.length ? tasks.map(t => <button key={t.id} className={`history-row ${taskId === t.id ? 'selected' : ''}`} onClick={() => setTaskId(t.id)}><span className="history-icon"><Code2 size={15} /></span><span className="history-title"><b>{t.title}</b><small>{new Date(t.created_at).toLocaleString()}</small></span><Status value={t.status} /></button>) : <div className="small-empty">No engineering tasks recorded for this project yet.</div>}</div>
      </div>
      <div className="workspace-right"><div className="panel execution-panel"><div className="panel-head"><div><div className="eyebrow">LIVE EXECUTION</div><h2>{task?.title || 'Select a task'}</h2></div>{task && <Status value={task.status} />}</div>{task ? <><p className="task-description">{task.description}</p>{task.plan?.length > 0 && <div className="plan-list"><h3>Execution plan</h3>{task.plan.map((item, index) => <div key={index} className="plan-item"><span>{String(index + 1).padStart(2, '0')}</span>{item.step}</div>)}</div>}<div className="timeline"><h3>Agent activity</h3>{events.length ? events.map(row => <div key={row.id} className="timeline-row"><span className="timeline-dot" /><div><b>{row.kind.replaceAll('_', ' ')}</b><p>{row.message}</p><small>{row.created_at ? new Date(row.created_at).toLocaleTimeString() : 'just now'}</small></div></div>) : <div className="small-empty">Waiting for execution events…</div>}</div>{task.result && <div className="agent-report"><h3>Final report</h3><p>{task.result}</p></div>}</> : <Empty icon={<Activity size={20} />} title="Execution details appear here" text="Create or select a task to see its plan, live events, test result and final report." />}</div>
        <div className="panel repo-panel"><div className="panel-head"><div><div className="eyebrow">REPOSITORY EXPLORER</div><h2>Healthcare application files</h2></div><span className="count-chip">{files.length}</span></div><div className="file-list">{files.length ? files.slice(0, 80).map(file => <button className={`file-row ${selectedFile?.path === file.path ? 'chosen' : ''}`} key={file.path} onClick={() => selectFile(file.path)}><FileCode2 size={15} /><span>{file.path}</span><small>{formatBytes(file.size)}</small></button>) : <div className="small-empty">No application files yet. Add or connect a healthcare codebase to begin engineering work.</div>}</div>{selectedFile && <div className="code-preview"><div className="code-title"><span><Code2 size={14} /> {selectedFile.path}</span><button className="icon-button tiny" aria-label="Close file preview" onClick={() => setSelectedFile(null)}><X size={14} /></button></div><pre>{selectedFile.content}</pre></div>}</div></div>
    </div>}</>
}

function Approvals({ token, notify }: { token: string; notify: (s: string, k?: Notice['kind']) => void }) {
  const [rows, setRows] = useState<any[]>([])
  const [busy, setBusy] = useState(true)
  const refresh = useCallback(() => { setBusy(true); api<any[]>('/approvals?pending_only=false', token).then(setRows).catch(e => notify(e.message, 'error')).finally(() => setBusy(false)) }, [token, notify])
  useEffect(refresh, [refresh])
  async function decide(id: string, decision: string) { try { await api(`/approvals/${id}/decision`, token, { method: 'POST', body: JSON.stringify({ decision, note: '' }) }); notify(decision === 'approved' ? 'Changes approved and applied' : 'Changes rejected'); refresh() } catch (e) { notify(e instanceof Error ? e.message : 'Decision failed', 'error') } }
  return <><PageHeading eyebrow="HUMAN CODE REVIEW" title="Code Approvals" description="Review sandbox-tested healthcare software changes. Only the owner of this project can approve or reject its proposals." />{busy ? <Loading /> : rows.length ? <div className="approval-list">{rows.map(row => { const testsPassed = row.details?.tests?.passed === true; return <article className="panel approval-card" key={row.id}><div className="approval-top"><div className="approval-icon"><ShieldCheck size={18} /></div><div className="approval-title"><h2>{row.action.replaceAll('_', ' ')}</h2><p>Engineering task {row.task_id} · {new Date(row.created_at).toLocaleString()}</p></div><Status value={row.decision} /></div>{row.details?.diff && <pre className="diff-view">{row.details.diff}</pre>}{row.details?.tests && <div className="test-result"><Terminal size={15} />Isolated sandbox tests: {row.details.tests.status || (row.details.tests.available ? row.details.tests.passed ? 'passed' : 'failed' : 'unavailable')}<span>{row.details.tests.output?.slice(0, 1000)}</span></div>}{row.decision === 'pending' && <div className="approval-actions"><button className="danger-button" onClick={() => decide(row.id, 'rejected')}><X size={15} /> Reject</button><button className="primary-button" disabled={!testsPassed} title={!testsPassed ? 'Sandbox tests must pass before changes can be applied' : undefined} onClick={() => decide(row.id, 'approved')}><Check size={15} /> Approve and apply</button></div>}</article>})}</div> : <div className="panel"><Empty icon={<ShieldCheck size={22} />} title="No code approvals pending" text="Tested code changes proposed by the engineering agent will appear here for authorized review." /></div>}</>
}

function Memory({ token, notify }: { token: string; notify: (s: string, k?: Notice['kind']) => void }) {
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<any[]>([])
  const [content, setContent] = useState('')
  const [type, setType] = useState('episodic')
  const [busy, setBusy] = useState(false)
  async function search(event: FormEvent) { event.preventDefault(); setBusy(true); try { const q = await api<any[]>(`/memory/search?query=${encodeURIComponent(query)}`, token); setRows(q) } catch (e) { notify(e instanceof Error ? e.message : 'Memory search failed', 'error') } finally { setBusy(false) } }
  async function save(event: FormEvent) { event.preventDefault(); try { await api('/memory', token, { method: 'POST', body: JSON.stringify({ content, memory_type: type }) }); setContent(''); notify('Memory saved') } catch (e) { notify(e instanceof Error ? e.message : 'Memory service is unavailable', 'error') } }
  return <><PageHeading eyebrow="PERSISTENT ENGINEERING CONTEXT" title="Engineering Memory" description="Search prior software engineering lessons relevant to healthcare application code. Store engineering knowledge only; use synthetic examples and never enter real patient data." /><div className="memory-grid"><form className="panel memory-search" onSubmit={search}><div className="panel-head"><div><div className="eyebrow">SEMANTIC RETRIEVAL</div><h2>Find relevant engineering memory</h2></div><Search size={18} /></div><div className="search-field"><Search size={16} /><input aria-label="Search memories" value={query} onChange={e => setQuery(e.target.value)} placeholder="e.g. appointment concurrency or input validation" /><button className="primary-button" disabled={busy || !query.trim()}>{busy ? <LoaderCircle className="spin" size={15} /> : 'Search'}</button></div><div className="memory-results">{rows.map((r: any) => <article className="memory-result" key={r.id}><div className="memory-result-head"><span className="mini-chip">{r.memory_type}</span><span>{Math.round(r.similarity * 100)}% similarity</span></div><p>{r.content}</p><small>{r.metadata?.project_id ? `Project ${r.metadata.project_id}` : 'User memory'}</small></article>)}{!rows.length && <div className="small-empty">Search saved engineering lessons from the configured semantic memory store.</div>}</div></form><form className="panel memory-create" onSubmit={save}><div className="eyebrow">ADD ENGINEERING MEMORY</div><h2>Save a useful software lesson</h2><p className="muted">Memory is linked to your account and indexed for later engineering tasks.</p><label>Memory type<select value={type} onChange={e => setType(e.target.value)}><option value="working">Working</option><option value="episodic">Episodic</option><option value="semantic">Semantic</option><option value="procedural">Procedural</option></select></label><label>Lesson<textarea rows={7} required maxLength={10000} value={content} onChange={e => setContent(e.target.value)} placeholder="Describe a software design decision, defect fix, or testing lesson using synthetic examples…" /></label><button className="secondary-button full"><BookOpen size={15} /> Save memory</button></form></div></>
}

function Analytics({ token }: { token: string }) {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/analytics/performance', token).then(setData).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="HEALTHCARE SOFTWARE QUALITY" title="Engineering analytics" description="Persisted task outcomes and isolated test-run history for healthcare application projects." />{error ? <ErrorState message={error} /> : !data ? <Loading /> : <><div className="panel chart-panel"><div className="section-heading"><div><h2>Healthcare code task outcomes</h2><p>Persisted task status totals</p></div></div>{Object.keys(data.tasks_by_status || {}).length ? <div className="bar-chart">{Object.entries(data.tasks_by_status).map(([label, value]: any) => <div className="bar-row" key={label}><span>{label.replaceAll('_', ' ')}</span><div><i style={{ width: `${Math.max(3, Math.min(100, value * 12))}%` }} /></div><b>{value}</b></div>)}</div> : <div className="small-empty">Task outcome metrics appear after engineering tasks run.</div>}</div><div className="panel chart-panel"><div className="section-heading"><div><h2>Recent isolated test runs</h2><p>Docker sandbox results saved by task</p></div></div>{data.test_runs.length ? data.test_runs.map((x: any, i: number) => <div className="test-row" key={i}><Status value={x.status} /><span>{x.exit_code === null ? 'No exit code' : `Exit ${x.exit_code}`}</span><span>{x.duration_seconds}s</span><small>{new Date(x.created_at).toLocaleString()}</small></div>) : <div className="small-empty">No isolated sandbox test runs are recorded yet.</div>}</div></>}</>
}

function Audit({ token }: { token: string }) {
  const [rows, setRows] = useState<any[]>([])
  const [error, setError] = useState('')
  useEffect(() => { api<any[]>('/audit', token).then(setRows).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="HEALTHCARE CODE TRACEABILITY" title="Engineering activity and audit" description="Recorded engineering, review, and project events. Audit visibility follows your account permissions." />{error ? <ErrorState message={error} /> : !rows ? <Loading /> : <div className="panel audit-list">{rows.length ? rows.map(row => <div className="audit-row" key={row.id}><span className="audit-symbol"><Activity size={15} /></span><div><b>{row.action.replaceAll('_', ' ')}</b><small>{row.entity_type} · {row.entity_id} · actor {row.actor_id || 'system'}</small></div><time>{new Date(row.created_at).toLocaleString()}</time></div>) : <Empty icon={<Activity size={21} />} title="No engineering audit events" text="Authorized project and code review actions will be recorded here." />}</div>}</>
}

function ObservationsPage({ token }: { token: string }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { api<any[]>('/observations', token).then(setRows).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="PASSIVE WORKFLOW MONITORING" title="Workflow observations" description="Redacted failure observations collected from persisted agent stage events. They do not change active task execution." />{error ? <ErrorState message={error} /> : !rows ? <Loading /> : <div className="panel audit-list">{rows.length ? rows.map(row => <div className="audit-row" key={row.id}><span className="audit-symbol"><CircleAlert size={15} /></span><div><b>{row.category.replaceAll('_', ' ')}</b><small>{row.stage} · project {row.project_id} · task {row.task_id}</small><small>{row.summary}</small></div><time>{new Date(row.created_at).toLocaleString()}</time></div>) : <Empty icon={<Activity size={21} />} title="No workflow failures observed" text="Failure observations appear when persisted agent stages report errors." />}</div>}</>
}

function AgentPerformancePage({ token }: { token: string }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { api<any[]>('/improvements/patterns', token).then(setRows).catch(e => setError(e.message)) }, [token])
  return <><PageHeading eyebrow="EVIDENCE-BASED REVIEW" title="Agent performance" description="Failure patterns count distinct tasks, so repeated retries within one task do not qualify as independent evidence." />{error ? <ErrorState message={error} /> : !rows ? <Loading /> : <div className="panel audit-list">{rows.length ? rows.map(row => <div className="audit-row" key={`${row.category}-${row.user_id}`}><span className="audit-symbol"><Activity size={15} /></span><div><b>{row.category.replaceAll('_', ' ')}</b><small>{row.independent_task_count} independent task{row.independent_task_count === 1 ? '' : 's'}</small></div><Status value={row.eligible_for_review ? 'review_eligible' : 'insufficient_evidence'} /></div>) : <Empty icon={<Activity size={21} />} title="No agent failure patterns yet" text="Patterns are reported after workflow failures are observed." />}</div>}<p className="hint">This view identifies recurring evidence only. It does not generate, approve, deploy, or roll back changes to Forge.</p></>
}

function SelfImprovementPage({ token }: { token: string }) {
  const [data, setData] = useState<any | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [notes, setNotes] = useState<Record<string, string>>({})
  async function reload() {
    try { setData(await api<any>('/improvements/overview', token)); setError('') }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load improvement workspace') }
  }
  useEffect(() => { void reload() }, [token])
  async function runAction(path: string, method: string, body?: unknown, success?: string) {
    setBusy(true)
    try { await api(path, token, { method, body: body === undefined ? undefined : JSON.stringify(body) }); setMessage(success || 'Action completed.'); await reload() }
    catch (e) { setMessage(e instanceof Error ? e.message : 'Action failed') }
    finally { setBusy(false) }
  }
  if (error) return <><PageHeading eyebrow="INTERNAL FORGE WORKSPACE" title="Self-improvement lifecycle" /><ErrorState message={error} /></>
  if (!data) return <><PageHeading eyebrow="INTERNAL FORGE WORKSPACE" title="Self-improvement lifecycle" /><Loading /></>
  return <>
    <PageHeading eyebrow="INTERNAL FORGE WORKSPACE" title="Self-improvement lifecycle"
      description="Recurring failures are evaluated across independent tasks. Candidate changes stay isolated until benchmarks pass, an authorized human approves, and a separate deployment action activates the immutable version."
      action={<button className="primary-button" disabled={busy || !data.can_approve} onClick={() => void runAction('/improvements/scan', 'POST', {}, 'Evidence scan finished.') }><RefreshCw size={15} /> Scan evidence</button>} />
    {!data.approval_configured && <div className="panel"><b>Approval is not configured.</b><p className="muted">Set FORGE_IMPROVEMENT_APPROVER_IDS to authorized account IDs or emails before approving or deploying internal agent changes.</p></div>}
    {message && <div className="panel" role="status">{message}</div>}
    <div className="metric-grid">
      <Metric label="Observed incidents" value={data.incident_count} icon={<CircleAlert size={17} />} foot="Redacted persisted failures" />
      <Metric label="Eligible patterns" value={data.patterns.filter((p: any) => p.eligible).length} icon={<Activity size={17} />} foot="Independent task threshold" />
      <Metric label="Proposals" value={data.proposals.length} icon={<ShieldCheck size={17} />} foot={`${data.proposal_counts.awaiting_approval || 0} awaiting review`} />
      <Metric label="Active agent version" value={data.active_version ? `v${data.active_version.version_number}` : 'Not initialized'} icon={<Code2 size={17} />} foot={data.active_version?.snapshot_sha256?.slice(0, 12) || 'Run migrations and initialize'} />
    </div>
    <section className="panel audit-list"><div className="section-heading"><div><div className="eyebrow">EVIDENCE EVALUATION</div><h2>Detected incidents and patterns</h2></div></div>
      {data.patterns.length ? data.patterns.map((pattern: any, i: number) => <div className="audit-row" key={`${pattern.category}-${pattern.stage}-${i}`}><span className="audit-symbol"><CircleAlert size={15} /></span><div><b>{pattern.category.replaceAll('_', ' ')} · {pattern.stage}</b><small>{pattern.independent_task_count} independent task(s) · severity {pattern.severity} · impact {pattern.impact_score} · confidence {pattern.confidence}</small><small>{pattern.error_type}</small></div><Status value={pattern.eligible ? 'eligible' : 'insufficient_evidence'} /></div>) : <Empty icon={<Activity size={21} />} title="No verified incidents" text="Only persisted failed or blocked task observations are considered." />}
    </section>
    <section className="panel audit-list"><div className="section-heading"><div><div className="eyebrow">ROOT CAUSE AND REGRESSION</div><h2>Improvement proposals</h2></div></div>
      {data.proposals.length ? data.proposals.map((proposal: any) => <article className="approval-card" key={proposal.id}>
        <div className="simple-row"><b>{proposal.category.replaceAll('_', ' ')}</b><Status value={proposal.status} /><small>{new Date(proposal.created_at).toLocaleString()}</small></div>
        <p><b>Responsible component:</b> {proposal.root_cause?.responsible_component || 'Analysis pending'} · <b>confidence:</b> {proposal.root_cause?.confidence ?? '—'}</p>
        <p><b>Symptom:</b> {proposal.root_cause?.symptom || '—'}</p><p><b>Root cause:</b> {proposal.root_cause?.root_cause || '—'}</p>
        <small>Evidence references: {(proposal.evidence?.evidence_refs || []).join(', ') || '—'} · {proposal.evidence?.distinct_task_count || 0} distinct tasks</small>
        <details><summary>Candidate change manifest (contents withheld)</summary>{(proposal.candidate_manifest || []).map((item: any) => <div className="simple-row" key={item.key}><code>{item.key}</code><small>SHA-256 {item.sha256}</small></div>)}</details>
        <details><summary>Benchmark comparison</summary><pre>{JSON.stringify(proposal.comparison || proposal.benchmark || {}, null, 2)}</pre></details>
        {proposal.status === 'awaiting_approval' && data.can_approve && <><label>Reviewer note<textarea maxLength={1000} value={notes[proposal.id] || ''} onChange={e => setNotes({ ...notes, [proposal.id]: e.target.value })} /></label><div className="simple-row"><button className="primary-button" disabled={busy} onClick={() => void runAction(`/improvements/proposals/${proposal.id}/decision`, 'POST', { decision: 'approved', note: notes[proposal.id] || '' }, 'Proposal approved.')}><Check size={15} /> Approve</button><button className="secondary-button" disabled={busy} onClick={() => void runAction(`/improvements/proposals/${proposal.id}/decision`, 'POST', { decision: 'rejected', note: notes[proposal.id] || '' }, 'Proposal rejected.')}>Reject</button></div></>}
        {proposal.status === 'approved' && data.can_approve && <button className="primary-button" disabled={busy} onClick={() => void runAction(`/improvements/proposals/${proposal.id}/deploy`, 'POST', undefined, 'Approved version deployed.')}><ArrowRight size={15} /> Deploy approved version</button>}
      </article>) : <Empty icon={<ShieldCheck size={21} />} title="No improvement proposals" text="Run an evidence scan when recurring verified failures become eligible." />}
    </section>
    <section className="panel audit-list"><div className="section-heading"><div><div className="eyebrow">IMMUTABLE SNAPSHOTS</div><h2>Agent versions</h2></div></div>
      {data.versions.map((version: any) => <div className="audit-row" key={version.id}><span className="audit-symbol"><Code2 size={15} /></span><div><b>Forge agent v{version.version_number} {version.active ? '· active' : ''}</b><small>SHA-256 {version.snapshot_sha256} · proposal {version.proposal_id || 'source baseline'}</small></div><time>{new Date(version.created_at).toLocaleString()}</time></div>)}
    </section>
    <section className="panel audit-list"><div className="section-heading"><div><div className="eyebrow">DEPLOYMENT JOURNAL</div><h2>Deployment and rollback history</h2></div></div>
      {data.deployments.map((item: any) => <div className="audit-row" key={item.id}><span className="audit-symbol"><RefreshCw size={15} /></span><div><b>{item.state} · target {item.target_version_id}</b><small>Previous {item.previous_version_id || 'none'} · {item.error || item.proposal_id}</small></div><time>{new Date(item.started_at).toLocaleString()}</time>{item.state === 'deployed' && item.previous_version_id && data.can_approve && <button className="text-button" disabled={busy} onClick={() => void runAction(`/improvements/deployments/${item.id}/rollback`, 'POST', undefined, 'Previous approved version restored.')}>Rollback</button>}</div>)}
      {!data.deployments.length && <Empty icon={<RefreshCw size={21} />} title="No deployments recorded" text="Approved versions are recorded here when activated." />}
    </section>
  </>
}

function Healthcare({ token, setPage, setWorkspacePrompt, notify }: { token: string; setPage: (p: Page) => void; setWorkspacePrompt: (prompt: EngineeringPrompt) => void; notify: (s: string, k?: Notice['kind']) => void }) {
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
  return <><PageHeading eyebrow="SYNTHETIC HEALTHCARE SOFTWARE DEMO" title="Healthcare workflow engineering" description="Exercise patient registration and appointment scheduling in a synthetic demo. This is software engineering functionality, not a production hospital system or clinical application." /><section className="panel scenario-panel"><div className="section-heading"><div><h2>Healthcare application engineering scenarios</h2><p>Start an agent task using synthetic test fixtures. Report-generation examples review software behavior only and do not create clinical reports.</p></div></div><div className="scenario-links">{healthcarePrompts.map((prompt, index) => <button className="scenario-link" type="button" key={prompt.title} onClick={() => { setWorkspacePrompt(prompt); setPage("workspace") }}><span className="module-card-icon">{index === 0 ? <UserRound size={17} /> : index === 1 ? <HeartPulse size={17} /> : <FileCode2 size={17} />}</span><span><b>{["Patient registration", "Appointment scheduling", "Medical report generation software"][index]}</b><small>{["Synthetic input validation and registration tests", "Booking conflict and concurrency checks", "Engineering example only; no medical advice or output"][index]}</small></span><ArrowRight size={15} /></button>)}</div></section>{!enabled ? <div className="panel"><Empty icon={<HeartPulse size={23} />} title="Demo is disabled" text="Enable HEALTHCARE_DEMO_ENABLED and USE_SYNTHETIC_PATIENT_DATA in local environment configuration. Real patient data must remain disabled." /></div> : <><div className="demo-banner"><ShieldCheck size={17} /><div><b>Synthetic educational environment only</b><span>No real patient data. Not clinically validated. No diagnosis or treatment recommendations.</span></div><button className="secondary-button" onClick={seed}>Load synthetic records</button></div><div className="demo-grid"><form className="panel memory-create" onSubmit={addPatient}><div className="eyebrow">PATIENT REGISTRATION</div><h2>Add synthetic patient</h2><label>Age<input type="number" min={0} max={120} value={age} onChange={e => setAge(e.target.value)} required /></label><button className="primary-button" disabled={busy}><Plus size={15} /> Register</button></form><div className="panel"><div className="panel-head"><div><div className="eyebrow">SYNTHETIC RECORDS</div><h2>Patients</h2></div><span className="count-chip">{patients.length}</span></div>{patients.map(p => <div className="simple-row" key={p.id}><UserRound size={16} /><b>{p.display_name}</b><span>Age {p.age}</span></div>)}</div><div className="panel"><div className="panel-head"><div><div className="eyebrow">PROVIDER DIRECTORY</div><h2>Doctors</h2></div><span className="count-chip">{doctors.length}</span></div>{doctors.map(d => <div className="simple-row" key={d.id}><UserRound size={16} /><b>{d.display_name}</b><span>{d.specialty}</span></div>)}<form className="doctor-form" onSubmit={addDoctor}><input aria-label="Synthetic doctor label" value={doctorName} onChange={e => setDoctorName(e.target.value)} placeholder="Doctor label" required /><input aria-label="Specialty" value={specialty} onChange={e => setSpecialty(e.target.value)} placeholder="Specialty" required /><button className="secondary-button">Add doctor</button></form></div></div><div className="panel appointment-panel"><div className="panel-head"><div><div className="eyebrow">SCHEDULING</div><h2>Appointments</h2></div><span className="count-chip">{appointments.length}</span></div><form className="appointment-form" onSubmit={book}><label>Patient<select value={patientId} onChange={e => setPatientId(e.target.value)} required><option value="">Select synthetic patient</option>{patients.map(p => <option key={p.id} value={p.id}>{p.display_name}</option>)}</select></label><label>Doctor<select value={doctorId} onChange={e => setDoctorId(e.target.value)} required><option value="">Select doctor</option>{doctors.map(d => <option key={d.id} value={d.id}>{d.display_name} · {d.specialty}</option>)}</select></label><label>Start time<input type="datetime-local" value={startsAt} onChange={e => setStartsAt(e.target.value)} required /></label><button className="primary-button"><Plus size={15} /> Check and book</button></form>{appointments.map(a => <div className="simple-row appointment-row" key={a.id}><HeartPulse size={15} /><b>{patients.find(p => p.id === a.patient_id)?.display_name || 'Synthetic patient'}</b><span>{new Date(a.starts_at).toLocaleString()}</span><Status value={a.status} />{a.status === 'booked' && <button className="text-button" onClick={() => cancel(a.id)}>Cancel</button>}</div>)}</div></>}</>
}

function SettingsPage({ token }: { token: string }) {
  const [provider, setProvider] = useState<any>(null)
  const [health, setHealth] = useState<any>(null)
  useEffect(() => { api('/settings/provider', token).then(setProvider).catch(() => setProvider({ provider: 'Unavailable', model: '—', api_key_configured: false })); fetch(`${API_ROOT}/health/ready`).then(r => r.json()).then(setHealth).catch(() => setHealth({ status: 'unreachable', checks: {} })) }, [token])
  return <><PageHeading eyebrow="HEALTHCARE ENGINEERING ENVIRONMENT" title="Agent settings" description="Review model configuration and live service health for code analysis, sandbox testing, and persistent engineering memory." /><div className="settings-grid"><div className="panel settings-card"><div className="panel-icon"><Command size={18} /></div><h2>Code analysis provider</h2><div className="setting-row"><span>Provider</span><b>{provider?.provider || 'Loading…'}</b></div><div className="setting-row"><span>Model</span><b>{provider?.model || 'Not configured'}</b></div><div className="setting-row"><span>API key</span><b>{provider?.api_key_configured ? 'Configured · hidden' : 'Missing'}</b></div><p className="hint">Provider credentials are configured in the environment. The key value is never displayed.</p></div><div className="panel settings-card"><div className="panel-icon lilac"><Activity size={18} /></div><h2>Engineering service health</h2><div className="setting-row"><span>Application</span><Status value={health?.status || 'checking'} /></div>{Object.entries(health?.checks || {}).map(([key, value]: any) => <div className="setting-row" key={key}><span>{key.replaceAll('_', ' ')}</span><Status value={value ? 'healthy' : 'unavailable'} /></div>)}<p className="hint">Readiness reflects live service checks; unavailable services can block code execution and persistent engineering memory.</p></div></div></>
}

function Status({ value }: { value: string | boolean }) { const name = String(value); const good = ['completed', 'approved', 'passed', 'healthy', 'indexed'].includes(name) || value === true; const bad = ['failed', 'blocked', 'rejected', 'cancelled', 'unavailable'].includes(name) || value === false; return <span className={`status-pill ${good ? 'good' : bad ? 'bad' : 'pending'}`}><i />{name.replaceAll('_', ' ')}</span> }
function Empty({ icon, title, text, action }: { icon: React.ReactNode; title: string; text: string; action?: React.ReactNode }) { return <div className="empty-state"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{text}</p>{action}</div> }
function Loading() { return <div className="panel loading-state"><LoaderCircle className="spin" size={19} /> Loading live data…</div> }
function ErrorState({ message }: { message: string }) { return <div className="panel error-state"><CircleAlert size={19} /><div><b>Could not load this data</b><p>{message}</p></div></div> }
function formatBytes(value: number) { return value < 1024 ? `${value} B` : value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` }

export default App
