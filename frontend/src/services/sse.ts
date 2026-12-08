import { token, markUnauthorized } from '../stores/auth'
import { API_BASE, ApiError, errorDetail } from './api'
import type { ChatEvent, ChatRequest } from './api'

export interface SseMessage {
  event: string
  data: string
}

/**
 * Incremental parser for a `text/event-stream` body.
 * Feed decoded text chunks via push(); chunks may split anywhere (mid-line, mid-event).
 */
export class SseParser {
  private buffer = ''
  private event = ''
  private data: string[] = []

  push(chunk: string): SseMessage[] {
    this.buffer += chunk
    const out: SseMessage[] = []
    for (;;) {
      const m = /\r\n|\n|\r/.exec(this.buffer)
      if (!m) break
      // A lone trailing "\r" may be the first half of "\r\n" split across chunks.
      if (m[0] === '\r' && m.index === this.buffer.length - 1) break
      const line = this.buffer.slice(0, m.index)
      this.buffer = this.buffer.slice(m.index + m[0].length)
      this.line(line, out)
    }
    return out
  }

  /** Call at end of stream: dispatches a final event that lacked the trailing blank line. */
  flush(): SseMessage[] {
    const out: SseMessage[] = []
    if (this.buffer !== '') {
      this.line(this.buffer.replace(/\r$/, ''), out)
      this.buffer = ''
    }
    this.line('', out)
    return out
  }

  private line(line: string, out: SseMessage[]): void {
    if (line === '') {
      if (this.data.length > 0) out.push({ event: this.event || 'message', data: this.data.join('\n') })
      this.event = ''
      this.data = []
      return
    }
    if (line.startsWith(':')) return
    const i = line.indexOf(':')
    const field = i === -1 ? line : line.slice(0, i)
    let value = i === -1 ? '' : line.slice(i + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') this.event = value
    else if (field === 'data') this.data.push(value)
  }
}

/** Turn a raw SSE message into a typed chat event (unknown events are dropped). */
export function toChatEvent(msg: SseMessage): ChatEvent | null {
  const known = ['conversation', 'token', 'tool_call', 'approval_required', 'memory_saved', 'sources', 'done', 'error']
  if (!known.includes(msg.event)) return null
  try {
    return { type: msg.event, data: JSON.parse(msg.data) } as ChatEvent
  } catch {
    return { type: 'error', data: { detail: `Ungültige Serverantwort (${msg.event})` } }
  }
}

/**
 * POST /chat and yield the streamed events. Abort with the given signal
 * (fetch then rejects with an AbortError).
 */
export async function* streamChat(req: ChatRequest, signal?: AbortSignal): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      Authorization: `Bearer ${token.value}`,
    },
    body: JSON.stringify(req),
    signal,
  })
  if (res.status === 401) markUnauthorized()
  if (!res.ok || !res.body) throw new ApiError(res.status, await errorDetail(res))

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  const parser = new SseParser()
  try {
    for (;;) {
      const { done, value } = await reader.read()
      const msgs = done ? parser.flush() : parser.push(value)
      for (const m of msgs) {
        const ev = toChatEvent(m)
        if (ev) yield ev
      }
      if (done) return
    }
  } finally {
    // Stops the body if the consumer bailed out early (no-op when finished).
    reader.cancel().catch(() => {})
  }
}
