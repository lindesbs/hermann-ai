import { afterEach, describe, expect, it, vi } from 'vitest'

describe('useChat memory_saved', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('adds a memory note item and keeps streaming the answer', async () => {
    // useChat reads localStorage at import time; the test environment is plain node.
    const store = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    })
    const sse =
      'event: conversation\ndata: {"id":"c1","title":"T"}\n\n' +
      'event: token\ndata: {"text":"Ok, "}\n\n' +
      'event: memory_saved\ndata: {"id":"m1","category":"Vorliebe","title":"Kaffee","action":"created"}\n\n' +
      'event: token\ndata: {"text":"gemerkt."}\n\n' +
      'event: done\ndata: {"message_id":"x"}\n\n'
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) =>
        url.endsWith('/chat') ? new Response(sse, { status: 200 }) : new Response('[]', { status: 200 }),
      ),
    )
    const { useChat } = await import('./useChat')
    const chat = useChat()
    const answer = await chat.send('Merk dir: Kaffee schwarz')

    expect(answer).toBe('Ok, gemerkt.')
    expect(chat.items.value.map((i) => i.kind)).toEqual(['message', 'message', 'memory'])
    expect(chat.items.value[2]).toMatchObject({ kind: 'memory', id: 'm1', title: 'Kaffee', action: 'created' })
  })
})
