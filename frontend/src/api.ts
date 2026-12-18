export const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1'
export const API_ROOT = API.replace(/\/api\/v1\/?$/, '')

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

export async function api<T>(path: string, token?: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let response: Response
  try {
    response = await fetch(`${API}${path}`, { ...options, headers })
  } catch {
    throw new ApiError(0, 'Could not reach the backend. Check that the API is running.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    const message = typeof body.detail === 'string' ? body.detail : typeof body.error === 'string' ? body.error : 'The request was not accepted. Check the entered values.'
    throw new ApiError(response.status, message)
  }
  return response.status === 204 ? undefined as T : response.json()
}

export function taskSocketUrl(taskId: string): string {
  const configured = import.meta.env.VITE_WS_URL
  const base = configured || API.replace(/^http/, 'ws')
  return `${base}/tasks/${taskId}/stream`
}
