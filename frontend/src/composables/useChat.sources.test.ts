import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const src = (n: number) => ({
  n,
  document_id: `d${n}`,
  title: `Doc ${n}`,
  path: `doc${n}.pdf`,
  heading: null,
  page: n,
  source_name: 'Handbücher',
})

describe('useChat sources', () => {
  beforeEach(() => {
    // useChat reads localStorage at import time; the test environment is plain node.
    const store = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    })
  })
  afterEach(() => vi.unstubAllGlobals())

  const ev = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`

  it('collects several sources events of one reply and shows the list once', async () => {
    const sse =
      ev('conversation', { id: 'c1', title: 'T' }) +
      ev('tool_call', { name: 'knowledge_search', args: { query: 'a' } }) +
      ev('sources', { items: [src(1), src(2)] }) +
      ev('token', { text: 'Laut [1] ' }) +
      ev('tool_call', { name: 'knowledge_search', args: { query: 'b' } }) +
      ev('sources', { items: [src(3)] }) +
      ev('token', { text: 'und [3].' }) +
      ev('done', { message_id: 'x' })
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) =>
        url.endsWith('/chat') ? new Response(sse, { status: 200 }) : new Response('[]', { status: 200 }),
      ),
    )
    const { useChat, sourceListKeys } = await import('./useChat')
    const chat = useChat()
    await chat.send('Wie wechsle ich den Filter?')

    const answers = chat.items.value.filter((i) => i.kind === 'message' && i.role === 'assistant')
    expect(answers).toHaveLength(2)
    for (const a of answers) expect(a.kind === 'message' && a.sources?.map((s) => s.n)).toEqual([1, 2, 3])
    // Only the last segment of the reply renders the "Quellen" list.
    expect([...sourceListKeys(chat.items.value)]).toEqual([answers[1].key])
  })

  it('loads persisted sources when a conversation is reopened', async () => {
    const conv = {
      id: 'c2',
      title: 'T',
      created_at: '',
      updated_at: '',
      messages: [
        { id: 'm1', role: 'user', content: 'Frage', source: 'text', created_at: '' },
        { id: 'm2', role: 'assistant', content: 'Antwort [1]', source: null, created_at: '', sources: [src(1)] },
        { id: 'm3', role: 'user', content: 'Noch eine', source: 'text', created_at: '' },
        { id: 'm4', role: 'assistant', content: 'Ohne', source: null, created_at: '' }, // older server: no field
      ],
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) =>
        new Response(url.endsWith('/conversations/c2') ? JSON.stringify(conv) : '[]', { status: 200 }),
      ),
    )
    const { useChat, sourceListKeys } = await import('./useChat')
    const chat = useChat()
    await chat.openConversation('c2')

    const byKey = Object.fromEntries(chat.items.value.map((i) => [i.key, i]))
    expect(byKey.m2).toMatchObject({ sources: [src(1)] })
    expect(byKey.m4).toMatchObject({ sources: [] })
    expect([...sourceListKeys(chat.items.value)]).toEqual(['m2'])
  })
})
