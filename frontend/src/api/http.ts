export interface ApiResp<T> {
  code: number
  message: string
  data: T
  trace_id: string
}

const TOKEN_KEY = 'lingshu_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function setToken(token: string) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  status: number
  code: number
  constructor(message: string, status = 0, code = -1) {
    super(message)
    this.status = status
    this.code = code
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(path, { ...init, headers })
  let payload: any = null
  try {
    payload = await res.json()
  } catch {
    payload = null
  }
  if (res.status === 401) {
    setToken('')
    if (!location.pathname.startsWith('/login')) location.href = '/login'
    throw new ApiError(payload?.message || '登录已失效', 401, 401)
  }
  if (!res.ok || (payload && payload.code !== 0)) {
    throw new ApiError(payload?.message || `请求失败（${res.status}）`, res.status, payload?.code)
  }
  return payload?.data as T
}

export const http = {
  get: <T>(path: string) => api<T>(path),
  post: <T>(path: string, body?: unknown) =>
    api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    api<T>(path, { method: 'PUT', body: JSON.stringify(body) }),
  patch: <T>(path: string, body?: unknown) =>
    api<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  del: <T>(path: string) => api<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => api<T>(path, { method: 'POST', body: form }),
}

export interface SseEvent {
  type: string
  [key: string]: any
}

export async function streamPost(
  path: string,
  body: Record<string, unknown>,
  onEvent: (evt: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(path, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    let message = `请求失败（${res.status}）`
    try {
      const j = await res.json()
      message = j.message || message
    } catch {
      /* ignore */
    }
    throw new ApiError(message, res.status)
  }
  if (!res.body) throw new ApiError('浏览器不支持流式响应')
  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() || ''
    for (const block of blocks) {
      const dataLine = block
        .split('\n')
        .filter((l) => l.startsWith('data:'))
        .map((l) => l.slice(5).trim())
        .join('')
      if (!dataLine) continue
      try {
        onEvent(JSON.parse(dataLine))
      } catch {
        /* ignore malformed */
      }
    }
  }
}

export function streamChat(
  agentId: string,
  body: Record<string, unknown>,
  onEvent: (evt: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamPost(`/api/v1/agents/${agentId}/chat/stream`, body, onEvent, signal)
}

export function streamWorkflow(
  workflowId: string,
  body: Record<string, unknown>,
  onEvent: (evt: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamPost(`/api/v1/workflows/${workflowId}/test-run`, body, onEvent, signal)
}
