/** Thin fetch wrapper for the AICG API envelope { success, data, error }. */

export interface PageMeta {
  total: number
  page: number
  limit: number
}

export interface ApiEnvelope<T> {
  success: boolean
  data: T | null
  error: string | null
  meta?: PageMeta | null
}

async function parseEnvelope<T>(response: Response): Promise<ApiEnvelope<T>> {
  let body: unknown
  try {
    body = await response.json()
  } catch {
    return { success: false, data: null, error: 'Unexpected server response' }
  }
  // Most endpoints return the { success, data, error } envelope. Guarded
  // failures raised via HTTPException instead return FastAPI's { detail: … };
  // normalize those into the envelope so callers have one error shape.
  if (body && typeof body === 'object' && 'success' in body) {
    return body as ApiEnvelope<T>
  }
  const detail = (body as { detail?: string } | null)?.detail
  return {
    success: response.ok,
    data: null,
    error: response.ok ? null : detail ?? 'Request failed',
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<ApiEnvelope<T>> {
  const response = await fetch(url, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  return parseEnvelope<T>(response)
}

/** Multipart upload — no JSON Content-Type so the browser sets the boundary. */
export async function apiUpload<T>(url: string, form: FormData): Promise<ApiEnvelope<T>> {
  const response = await fetch(url, { method: 'POST', credentials: 'include', body: form })
  return parseEnvelope<T>(response)
}

export function apiGet<T>(url: string): Promise<ApiEnvelope<T>> {
  return request<T>(url)
}

export function apiPost<T>(url: string, body?: unknown): Promise<ApiEnvelope<T>> {
  return request<T>(url, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export function apiPut<T>(url: string, body: unknown): Promise<ApiEnvelope<T>> {
  return request<T>(url, { method: 'PUT', body: JSON.stringify(body) })
}

export function apiPatch<T>(url: string, body: unknown): Promise<ApiEnvelope<T>> {
  return request<T>(url, { method: 'PATCH', body: JSON.stringify(body) })
}

export function apiDelete<T>(url: string): Promise<ApiEnvelope<T>> {
  return request<T>(url, { method: 'DELETE' })
}

/* ---- Server-sent-events streaming (chat answers) ---- */

export interface StreamStatus {
  stage: string
  meetings?: string[]
}

export interface StreamHandlers<T> {
  onStatus?: (status: StreamStatus) => void
  onDelta: (text: string) => void
  onDone: (data: T) => void
  onError: (message: string) => void
}

/** Parse one SSE frame ("event: X\ndata: {...}") into its type + payload. */
function parseSseFrame(frame: string): { event: string; data: unknown } | null {
  let event = ''
  let data = ''
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data += line.slice(5).trim()
  }
  if (!event || !data) return null
  try {
    return { event, data: JSON.parse(data) }
  } catch {
    return null
  }
}

/** Feed SSE bytes chunk-by-chunk; dispatches each complete frame. Exported for tests. */
export function createSseParser(dispatch: (event: string, data: unknown) => void) {
  let buffer = ''
  return (chunk: string) => {
    buffer += chunk
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) !== -1) {
      const frame = parseSseFrame(buffer.slice(0, sep))
      buffer = buffer.slice(sep + 2)
      if (frame) dispatch(frame.event, frame.data)
    }
  }
}

/**
 * POST to an SSE endpoint and stream the response. Pre-stream failures
 * (400/401/429 — JSON bodies) are normalized through the envelope into
 * onError; mid-stream failures arrive as in-band `error` events.
 */
export async function apiPostStream<T>(
  url: string,
  body: unknown,
  handlers: StreamHandlers<T>,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(body),
    })
  } catch {
    handlers.onError('Network error — check your connection and try again.')
    return
  }

  const contentType = response.headers.get('content-type') ?? ''
  if (!response.ok || !contentType.includes('text/event-stream')) {
    const envelope = await parseEnvelope<T>(response)
    handlers.onError(envelope.error ?? 'Request failed')
    return
  }
  if (!response.body) {
    handlers.onError('Streaming is not supported by this browser.')
    return
  }

  let sawTerminal = false
  const feed = createSseParser((event, data) => {
    if (event === 'status') handlers.onStatus?.(data as StreamStatus)
    else if (event === 'delta') handlers.onDelta((data as { text: string }).text)
    else if (event === 'done') {
      sawTerminal = true
      handlers.onDone(data as T)
    } else if (event === 'error') {
      sawTerminal = true
      handlers.onError((data as { message: string }).message)
    }
  })

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      feed(decoder.decode(value, { stream: true }))
    }
  } catch {
    if (!sawTerminal) handlers.onError('The connection dropped mid-answer — try again.')
    return
  }
  if (!sawTerminal) handlers.onError('The answer stream ended unexpectedly — try again.')
}
