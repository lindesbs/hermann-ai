import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, type SourceRef } from './api'
import { fileUrl, mergeSources, openDocument, parseGlobs, shouldPoll, sourceLabel, validateSource } from './knowledge'
import { renderMarkdown } from './markdown'
import { token } from '../stores/auth'

const ref = (n: number, extra: Partial<SourceRef> = {}): SourceRef => ({
  n,
  document_id: `d${n}`,
  title: `Doc ${n}`,
  path: `a/doc${n}.pdf`,
  heading: null,
  page: null,
  source_name: 'Handbücher',
  ...extra,
})

describe('knowledge helpers', () => {
  it('polls only while a source is queued or indexing', () => {
    expect(shouldPoll([])).toBe(false)
    expect(shouldPoll([{ status: 'idle' }, { status: 'error' }])).toBe(false)
    expect(shouldPoll([{ status: 'idle' }, { status: 'queued' }])).toBe(true)
    expect(shouldPoll([{ status: 'indexing' }])).toBe(true)
  })

  it('parses comma/line separated globs', () => {
    expect(parseGlobs(' **/*.pdf, *.md\n\nArchiv/** ,*.md ')).toEqual(['**/*.pdf', '*.md', 'Archiv/**'])
    expect(parseGlobs('')).toEqual([])
  })

  it('formats source labels', () => {
    expect(sourceLabel(ref(1, { heading: 'Kapitel › Abschnitt', page: 3 }))).toBe('Doc 1 – Kapitel › Abschnitt, S. 3')
    expect(sourceLabel(ref(2))).toBe('Doc 2')
    expect(sourceLabel(ref(3, { page: 0 }))).toBe('Doc 3, S. 0')
  })

  it('merges sources across events, replacing repeated numbers, sorted by n', () => {
    const acc: SourceRef[] = []
    mergeSources(acc, [ref(2), ref(1)])
    mergeSources(acc, [ref(3), ref(2, { title: 'Neu' })])
    expect(acc.map((s) => [s.n, s.title])).toEqual([
      [1, 'Doc 1'],
      [2, 'Neu'],
      [3, 'Doc 3'],
    ])
  })

  it('validates the source form', () => {
    const base = { name: 'X', kind: 'local' as const, path: '/data', connection: '' }
    expect(validateSource(base)).toEqual({})
    expect(validateSource({ ...base, path: 'relativ' }).path).toMatch(/absolut/)
    expect(validateSource({ ...base, kind: 'webdav', path: 'Docs' })).toEqual({
      connection: 'Bitte den Namen der Nextcloud-Verbindung angeben.',
    })
    expect(validateSource({ ...base, name: ' ', path: '' }, true)).toEqual({ name: 'Bitte einen Namen eingeben.' })
  })

  it('adds the page fragment only for PDFs', () => {
    expect(fileUrl('blob:x', 'application/pdf', 4)).toBe('blob:x#page=4')
    expect(fileUrl('blob:x', 'application/pdf', null)).toBe('blob:x')
    expect(fileUrl('blob:x', 'text/markdown', 4)).toBe('blob:x')
  })
})

describe('citation links in markdown', () => {
  it('links known [n] markers, leaves code and unknown numbers alone', () => {
    const html = renderMarkdown('Laut [1] und [7], siehe `[2]`.\n\n```\n[1]\n```', [
      ref(1, { heading: 'Einbau <A>', page: 3 }),
      ref(2),
    ])
    expect(html).toContain(
      '<a href="#" class="cite" data-cite="1" title="Doc 1 – Einbau &lt;A&gt;, S. 3">[1]</a> und [7], siehe <code>[2]</code>',
    )
    expect(html).toContain('<pre><code>[1]\n</code></pre>')
    expect(html.match(/class="cite"/g)).toHaveLength(1)
  })

  it('handles adjacent markers and plain rendering without sources', () => {
    expect(renderMarkdown('A [1][2]', [ref(1), ref(2)]).match(/data-cite="\d"/g)).toEqual(['data-cite="1"', 'data-cite="2"'])
    expect(renderMarkdown('A [1]')).toBe('<p>A [1]</p>\n')
  })
})

describe('knowledge api client', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  token.value = 'tok'
  const stub = (body: unknown = [], status = 200, headers: Record<string, string> = {}) => {
    const f = vi.fn().mockImplementation(async () =>
      status === 204 ? new Response(null, { status }) : new Response(typeof body === 'string' ? body : JSON.stringify(body), { status, headers }),
    )
    vi.stubGlobal('fetch', f)
    return f
  }

  it('uses the contract routes, methods and bodies', async () => {
    const f = stub({})
    await api.listSources()
    await api.getSource('s 1')
    await api.createSource({ name: 'N', kind: 'webdav', path: '/Docs', connection: 'nextcloud', include: ['*.pdf'], exclude: [] })
    await api.updateSource('s1', { enabled: false })
    await api.reindexSource('s1')
    await api.reindexSource('s1', true)
    await api.listDocuments('s1')
    await api.listDocuments('s1', { q: ' Heizung ', errors: true })
    await api.searchKnowledge({ query: 'Filter wechseln', limit: 10 })
    await api.getDocument('d1')
    stub(null, 204)
    await api.deleteSource('s1')

    expect(f.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body])).toEqual([
      ['GET', '/api/v1/sources', undefined],
      ['GET', '/api/v1/sources/s%201', undefined],
      [
        'POST',
        '/api/v1/sources',
        '{"name":"N","kind":"webdav","path":"/Docs","connection":"nextcloud","include":["*.pdf"],"exclude":[]}',
      ],
      ['PATCH', '/api/v1/sources/s1', '{"enabled":false}'],
      ['POST', '/api/v1/sources/s1/reindex', undefined],
      ['POST', '/api/v1/sources/s1/reindex?full=true', undefined],
      ['GET', '/api/v1/sources/s1/documents', undefined],
      ['GET', '/api/v1/sources/s1/documents?q=Heizung&errors=true', undefined],
      ['POST', '/api/v1/knowledge/search', '{"query":"Filter wechseln","limit":10}'],
      ['GET', '/api/v1/documents/d1', undefined],
    ])
    const del = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect([del[1].method, del[0]]).toEqual(['DELETE', '/api/v1/sources/s1'])
    expect(f.mock.calls[0][1].headers.get('Authorization')).toBe('Bearer tok')
  })

  it('surfaces 422 details as ApiError', async () => {
    stub({ detail: 'Pfad existiert nicht.' }, 422)
    await expect(api.createSource({ name: 'N', kind: 'local', path: '/nope' })).rejects.toMatchObject({
      status: 422,
      detail: 'Pfad existiert nicht.',
    })
  })

  it('fetches the document file as blob with auth and opens a PDF at the page', async () => {
    const f = stub('%PDF-1.7', 200, { 'Content-Type': 'application/pdf' })
    const win = { location: { href: '' }, close: vi.fn() }
    const open = vi.fn().mockReturnValue(win)
    vi.stubGlobal('window', { open })
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:http://x/1')
    vi.spyOn(globalThis, 'setTimeout').mockImplementation((() => 0) as never)

    await openDocument('d 1', 5)

    expect(f.mock.calls[0][0]).toBe('/api/v1/documents/d%201/file')
    expect(f.mock.calls[0][1].headers.get('Authorization')).toBe('Bearer tok')
    expect(open).toHaveBeenCalledWith('', '_blank') // before the await → not blocked as popup
    expect(win.location.href).toBe('blob:http://x/1#page=5')
  })

  it('closes the pre-opened tab when the file cannot be loaded', async () => {
    stub({ detail: 'Nicht gefunden' }, 404)
    const win = { location: { href: '' }, close: vi.fn() }
    vi.stubGlobal('window', { open: vi.fn().mockReturnValue(win) })
    await expect(openDocument('d1')).rejects.toMatchObject({ status: 404 })
    expect(win.close).toHaveBeenCalled()
  })
})
