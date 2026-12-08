import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, memoryQuery, type Memory } from './api'
import { groupByCategory, orderedCounts, parseTags, validateMemory } from './memory'

const mem = (id: string, category: string): Memory =>
  ({
    id,
    category,
    title: id,
    content: 'x',
    tags: [],
    source: 'manual',
    conversation_id: null,
    created_at: '2026-12-08T10:00:00Z',
    updated_at: '2026-12-08T10:00:00Z',
  }) as Memory

describe('memory helpers', () => {
  it('groups in contract order, keeps item order, appends unknown categories', () => {
    const groups = groupByCategory([mem('a', 'Fakt'), mem('b', 'Person'), mem('c', 'Fakt'), mem('d', 'Hobby')])
    expect(groups.map((g) => g.category)).toEqual([
      'Person',
      'Projekt',
      'Vorliebe',
      'Fakt',
      'Entscheidung',
      'Termin/Routine',
      'Sonstiges',
      'Hobby',
    ])
    expect(groups[3].items.map((m) => m.id)).toEqual(['a', 'c'])
    expect(groups[1].items).toEqual([])
  })

  it('orders category counts and fills missing ones with 0', () => {
    const out = orderedCounts([
      { id: 'Sonstiges', count: 2 },
      { id: 'Person', count: 1 },
    ])
    expect(out[0]).toEqual({ id: 'Person', count: 1 })
    expect(out[6]).toEqual({ id: 'Sonstiges', count: 2 })
    expect(out.filter((c) => c.count === 0)).toHaveLength(5)
  })

  it('parses comma-separated tags', () => {
    expect(parseTags(' essen, Morgens ,, essen,ESSEN ')).toEqual(['essen', 'Morgens'])
    expect(parseTags('')).toEqual([])
  })

  it('validates with German messages', () => {
    expect(validateMemory({ category: '', title: ' ', content: '' })).toEqual({
      category: 'Bitte eine Kategorie wählen.',
      title: 'Bitte einen Titel eingeben.',
      content: 'Bitte einen Inhalt eingeben.',
    })
    expect(validateMemory({ category: 'Fakt', title: 'T', content: 'C' })).toEqual({})
  })
})

describe('memory api client', () => {
  afterEach(() => vi.unstubAllGlobals())

  const stub = (body: unknown = [], status = 200) => {
    const f = vi.fn().mockImplementation(async () =>
      status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body), { status }),
    )
    vi.stubGlobal('fetch', f)
    return f
  }

  it('builds query strings without empty values', () => {
    expect(memoryQuery()).toBe('')
    expect(memoryQuery({ category: '', tag: ' ', q: '' })).toBe('')
    expect(memoryQuery({ category: 'Termin/Routine', tag: 'arbeit', q: 'Kaffee & Tee' })).toBe(
      '?category=Termin%2FRoutine&tag=arbeit&q=Kaffee+%26+Tee',
    )
  })

  it('uses the right routes and methods', async () => {
    const f = stub({})
    await api.listMemories({ q: 'kaffee' })
    await api.memoryCategories()
    await api.getMemory('id 1')
    await api.createMemory({ category: 'Fakt', title: 'T', content: 'C', tags: ['a'] })
    await api.updateMemory('m1', { title: 'Neu' })
    await api.exportMemories('md')
    stub(null, 204)
    await api.deleteMemory('m1')

    const calls = f.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body])
    expect(calls).toEqual([
      ['GET', '/api/v1/memories?q=kaffee', undefined],
      ['GET', '/api/v1/memories/categories', undefined],
      ['GET', '/api/v1/memories/id%201', undefined],
      ['POST', '/api/v1/memories', '{"category":"Fakt","title":"T","content":"C","tags":["a"]}'],
      ['PATCH', '/api/v1/memories/m1', '{"title":"Neu"}'],
      ['GET', '/api/v1/memories/export?format=md', undefined],
    ])
    const del = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect([del[1].method, del[0]]).toEqual(['DELETE', '/api/v1/memories/m1'])
    expect(f.mock.calls[4][1].headers.get('Content-Type')).toBe('application/json')
  })
})
