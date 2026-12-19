import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'

afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks() })

describe('project deletion', () => {
  it('confirms by project name, deletes, and refreshes the project list', async () => {
    localStorage.setItem('forge_token', 'test-token')
    const project = { id: 'p1', name: 'Calculator acceptance', description: '', created_at: '2026-01-01T00:00:00Z' }
    let listCalls = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'x@example.invalid', full_name: 'Test', role: 'engineer' }))
      if (url.endsWith('/projects') && (!init || init.method !== 'DELETE')) { listCalls++; return new Response(JSON.stringify(listCalls === 1 ? [project] : [])) }
      if (url.endsWith('/projects/p1') && init?.method === 'DELETE') return new Response(null, { status: 204 })
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /healthcare projects/i }))
    await screen.findByText('Calculator acceptance')
    await user.click(screen.getByRole('button', { name: 'Delete Calculator acceptance' }))
    await waitFor(() => expect(screen.queryByText('Calculator acceptance')).not.toBeInTheDocument())
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('Calculator acceptance'))
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/projects/p1'), expect.objectContaining({ method: 'DELETE' }))
    expect(listCalls).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('Project “Calculator acceptance” deleted')).toBeInTheDocument()
  })

  it('registers then signs in without granting a special first-user role', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/auth/register')) return new Response(JSON.stringify({ role: 'engineer' }), { status: 201 })
      if (url.endsWith('/auth/login')) return new Response(JSON.stringify({ access_token: 'registered-token' }))
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'new@example.invalid', full_name: 'New User', role: 'engineer' }))
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/dashboard')) return new Response(JSON.stringify({ project_count: 0, task_count: 0, tasks_by_status: {}, recent_tasks: [] }))
      if (url.endsWith('/approvals?pending_only=true')) return new Response(JSON.stringify([]))
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: 'Create an account' }))
    await user.type(screen.getByLabelText('Full name'), 'New User')
    await user.type(screen.getByLabelText('Email address'), 'new@example.invalid')
    await user.type(screen.getByLabelText('Password'), 'a-long-registration-password')
    await user.click(screen.getByRole('button', { name: /Create account/ }))
    await screen.findByText('Engineering overview')
    expect(localStorage.getItem('forge_token')).toBe('registered-token')
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/auth/register'), expect.objectContaining({ method: 'POST' }))
    expect(screen.getByText('engineer')).toBeInTheDocument()
    await waitFor(() => expect(screen.getAllByText('Services ready')).toHaveLength(2))
  })

  it('renders the self-improvement workspace from authenticated APIs without prompt contents', async () => {
    localStorage.setItem('forge_token', 'test-token')
    const overview = {
      can_approve: false, approval_configured: false, incident_count: 3,
      patterns: [{ category: 'agent_stage_failure', stage: 'plan', independent_task_count: 3,
        severity: 'high', impact_score: 0.8, confidence: 0.97, error_type: 'ValueError', eligible: true }],
      proposal_counts: { awaiting_approval: 1 },
      proposals: [{ id: 'proposal-1', category: 'agent_stage_failure', status: 'awaiting_approval',
        root_cause: { responsible_component: 'planning', confidence: 0.9, symptom: 'Recurring failure', root_cause: 'Structured output issue' },
        evidence: { evidence_refs: ['opaque-ref'], distinct_task_count: 3 },
        candidate_manifest: [{ key: 'planning.system_prompt', sha256: 'abc123' }],
        comparison: { improved: true, mandatory_checks_passed: true, deployable: true }, created_at: '2026-01-01T00:00:00Z' }],
      active_version: { version_number: 1, snapshot_sha256: 'baseline-hash' },
      versions: [{ id: 'v1', version_number: 1, snapshot_sha256: 'baseline-hash', active: true, created_at: '2026-01-01T00:00:00Z' }],
      deployments: [],
    }
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'x@example.invalid', full_name: 'Test', role: 'engineer' }))
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/improvements/overview')) return new Response(JSON.stringify(overview))
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Improvement lifecycle' }))
    expect(await screen.findByText('Self-improvement lifecycle')).toBeInTheDocument()
    expect(await screen.findByText('Structured output issue')).toBeInTheDocument()
    expect(screen.getByText('planning.system_prompt')).toBeInTheDocument()
    expect(screen.queryByText(/Return a JSON array/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Scan evidence/ })).toBeDisabled()
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/improvements/overview'), expect.objectContaining({ headers: expect.any(Headers) }))
  })

  it('records human approval and separate deployment through the improvement APIs', async () => {
    localStorage.setItem('forge_token', 'test-token')
    let status = 'awaiting_approval'
    let activeVersion = 1
    let deployments: any[] = []
    const overview = () => ({ can_approve: true, approval_configured: true, incident_count: 3,
      patterns: [], proposal_counts: { awaiting_approval: status === 'awaiting_approval' ? 1 : 0 },
      proposals: [{ id: 'proposal-1', category: 'agent_stage_failure', status,
        root_cause: { responsible_component: 'planning', confidence: .9, root_cause: 'Evidence-linked cause' },
        evidence: { evidence_refs: ['opaque-ref'], distinct_task_count: 3 },
        candidate_manifest: [{ key: 'planning.system_prompt', sha256: 'candidate-hash' }],
        comparison: { deployable: true, mandatory_checks_passed: true },
        candidate_version: status === 'approved' || status === 'deployed' ? { id: 'v2', version_number: 2 } : null,
        created_at: '2026-01-01T00:00:00Z' }],
      active_version: { id: activeVersion === 1 ? 'v1' : 'v2', version_number: activeVersion, snapshot_sha256: 'hash' },
      versions: [{ id: 'v1', version_number: 1, active: activeVersion === 1, snapshot_sha256: 'base', created_at: '2026-01-01T00:00:00Z' }],
      deployments })
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'owner@example.invalid', full_name: 'Owner', role: 'engineer' }))
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/improvements/overview')) return new Response(JSON.stringify(overview()))
      if (url.endsWith('/improvements/proposals/proposal-1/decision') && init?.method === 'POST') { status = 'approved'; return new Response(JSON.stringify({ id: 'proposal-1', status })) }
      if (url.endsWith('/improvements/proposals/proposal-1/deploy') && init?.method === 'POST') { status = 'deployed'; activeVersion = 2; deployments = [{ id: 'd1', state: 'deployed', target_version_id: 'v2', previous_version_id: 'v1', proposal_id: 'proposal-1', started_at: '2026-01-01T00:00:00Z' }]; return new Response(JSON.stringify({ id: 'd1', state: 'deployed' })) }
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Improvement lifecycle' }))
    await user.click(await screen.findByRole('button', { name: /Approve/ }))
    await user.click(await screen.findByRole('button', { name: /Deploy approved version/ }))
    expect(await screen.findByText(/deployed · target v2/)).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/improvements/proposals/proposal-1/decision'), expect.objectContaining({ method: 'POST' }))
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/improvements/proposals/proposal-1/deploy'), expect.objectContaining({ method: 'POST' }))
  })
})

describe('project editing', () => {
  const project = { id: 'p-edit', name: 'Synthetic appointments', description: 'Existing description', created_at: '2026-01-01T00:00:00Z' }

  function mockProjectApi(patchResponse: (body: any) => Response) {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'x@example.invalid', full_name: 'Test', role: 'engineer' }))
      if (url.endsWith('/projects') && (!init || init.method !== 'PATCH')) return new Response(JSON.stringify([project]))
      if (url.endsWith('/projects/p-edit') && init?.method === 'PATCH') return patchResponse(JSON.parse(String(init.body)))
      if (url.endsWith('/dashboard')) return new Response(JSON.stringify({ project_count: 1, task_count: 0, tasks_by_status: {}, recent_tasks: [] }))
      if (url.endsWith('/approvals?pending_only=true')) return new Response(JSON.stringify([]))
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    return fetchMock
  }

  async function openProjects(user: ReturnType<typeof userEvent.setup>) {
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /Healthcare Projects/i }))
    await screen.findByText(project.name)
    await user.click(screen.getByRole('button', { name: `Edit ${project.name}` }))
  }

  it('updates the project through PATCH and reports success', async () => {
    localStorage.setItem('forge_token', 'test-token')
    const updated = { ...project, name: 'Updated appointments', description: 'Validated booking flow' }
    const fetchMock = mockProjectApi(body => new Response(JSON.stringify({ ...updated, ...body })))
    const user = userEvent.setup()
    await openProjects(user)
    await user.clear(screen.getByLabelText('Project name'))
    await user.type(screen.getByLabelText('Project name'), updated.name)
    await user.clear(screen.getByLabelText('Project description'))
    await user.type(screen.getByLabelText('Project description'), updated.description)
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(await screen.findByText(updated.name)).toBeInTheDocument()
    expect(await screen.findByText('Project updated')).toBeInTheDocument()
    const patchCall = fetchMock.mock.calls.find(([url, init]) => String(url).endsWith('/projects/p-edit') && init?.method === 'PATCH')
    expect(patchCall).toBeDefined()
    expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({ name: updated.name, description: updated.description })
  })

  it('validates a blank name and shows API failure without closing the form', async () => {
    localStorage.setItem('forge_token', 'test-token')
    const fetchMock = mockProjectApi(() => new Response(JSON.stringify({ detail: 'Project update was rejected' }), { status: 409 }))
    const user = userEvent.setup()
    await openProjects(user)
    const name = screen.getByLabelText('Project name')
    await user.clear(name)
    await user.type(name, '   ')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Project name is required.')
    expect(fetchMock.mock.calls.some(([url, init]) => String(url).endsWith('/projects/p-edit') && init?.method === 'PATCH')).toBe(false)

    await user.clear(name)
    await user.type(name, 'Synthetic appointments revised')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Project update was rejected')
    expect(screen.getByRole('form', { name: `Edit ${project.name}` })).toBeInTheDocument()
  })
})

describe('repository ZIP upload', () => {
  it('uploads a repository ZIP from Healthcare Projects and rejects non-zip files', async () => {
    localStorage.setItem('forge_token', 'test-token')
    const project = { id: 'p1', name: 'Calculator acceptance', description: '', created_at: '2026-01-01T00:00:00Z' }
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/health/ready')) return new Response(JSON.stringify({ status: 'ready', checks: {} }))
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: 'u1', email: 'x@example.invalid', full_name: 'Test', role: 'engineer' }))
      if (url.endsWith('/projects')) return new Response(JSON.stringify([project]))
      if (url.endsWith('/projects/p1/repository/upload-zip') && init?.method === 'POST') {
        return new Response(JSON.stringify({ uploaded_count: 2, files: ['app.py', 'README.md'] }), { status: 201 })
      }
      return new Response(JSON.stringify([]))
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup({ applyAccept: false })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /healthcare projects/i }))
    await screen.findByText('Calculator acceptance')

    const input = screen.getByLabelText('Upload Repository ZIP for Calculator acceptance') as HTMLInputElement
    const badFile = new File(['hello'], 'notes.txt', { type: 'text/plain' })
    await user.upload(input, badFile)
    expect(await screen.findByText('Please select a .zip archive')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/upload-zip'))).toBe(false)

    const zipFile = new File([new Uint8Array([80, 75, 5, 6])], 'repo.zip', { type: 'application/zip' })
    await user.upload(input, zipFile)
    expect(await screen.findByText('Uploaded 2 file(s) into “Calculator acceptance”')).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/projects/p1/repository/upload-zip'),
      expect.objectContaining({ method: 'POST', body: zipFile }),
    )
  })
})
