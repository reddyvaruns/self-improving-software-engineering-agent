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
})
