import { afterEach, describe, expect, it, vi } from 'vitest'
import { SseParser, streamChat } from './sse'
import { stripMarkdown } from './markdown'
import { tokenRequired } from '../stores/auth'

describe('SseParser', () => {
  it('parses multiple events in one chunk', () => {
    const p = new SseParser()
    const out = p.push('event: token\ndata: {"text":"a"}\n\nevent: done\ndata: {"message_id":"1"}\n\n')
    expect(out).toEqual([
      { event: 'token', data: '{"text":"a"}' },
      { event: 'done', data: '{"message_id":"1"}' },
    ])
  })

  it('handles chunks split mid-line and mid-event', () => {
    const p = new SseParser()
    const raw = 'event: token\ndata: {"text":"Hallo Welt"}\n\nevent: done\ndata: {}\n\n'
    const out = []
    for (const ch of raw) out.push(...p.push(ch))
    expect(out).toEqual([
      { event: 'token', data: '{"text":"Hallo Welt"}' },
      { event: 'done', data: '{}' },
    ])
  })

  it('handles CRLF split across chunks, multi-line data, comments and flush', () => {
    const p = new SseParser()
    expect(p.push(': ping\r')).toEqual([])
    expect(p.push('\nevent: token\r\ndata: a\r\ndata: b\r')).toEqual([])
    expect(p.push('\n\r\n')).toEqual([{ event: 'token', data: 'a\nb' }])
    expect(p.push('data:x')).toEqual([])
    expect(p.flush()).toEqual([{ event: 'message', data: 'x' }])
  })
})

describe('streamChat', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('yields typed events from a chunked response body', async () => {
    const chunks = [
      'event: conversation\ndata: {"id":"c1","title":"T"}\n',
      '\nevent: token\ndata: {"te',
      'xt":"Hi"}\n\nevent: done\ndata: {"message_id":"m1"}\n\n',
    ]
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        for (const s of chunks) c.enqueue(new TextEncoder().encode(s))
        c.close()
      },
    })
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    const events = []
    for await (const e of streamChat({ conversation_id: null, message: 'x', mode: 'fast', source: 'text' }))
      events.push(e)

    expect(events).toEqual([
      { type: 'conversation', data: { id: 'c1', title: 'T' } },
      { type: 'token', data: { text: 'Hi' } },
      { type: 'done', data: { message_id: 'm1' } },
    ])
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/chat')
    expect(init.headers.Authorization).toMatch(/^Bearer /)
  })

  it('flags 401 so the token dialog opens', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"bad token"}', { status: 401 })))
    tokenRequired.value = false
    const gen = streamChat({ conversation_id: null, message: 'x', mode: 'think', source: 'text' })
    await expect(gen.next()).rejects.toThrow('bad token')
    expect(tokenRequired.value).toBe(true)
  })
})

describe('stripMarkdown', () => {
  it('removes markdown syntax and code blocks', () => {
    expect(stripMarkdown('# Titel\n\n**fett** und *kursiv* [Link](http://x)\n\n```py\ncode\n```\n- Punkt')).toBe(
      'Titel\nfett und kursiv Link\nPunkt',
    )
  })
})
