import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { connectionInput, connectionPatch, type ConnectionForm, validateConnection } from './connections'
import { token } from '../stores/auth'

const form = (extra: Partial<ConnectionForm> = {}): ConnectionForm => ({
  type: 'nextcloud',
  name: 'nextcloud',
  base_url: 'https://cloud.example.org',
  username: 'ich',
  secret: 'geheim',
  ...extra,
})

describe('connection helpers', () => {
  it('browser login replaces username and secret', () => {
    const f = form({ username: '', secret: '', login_token: 'tok' })
    expect(validateConnection(f)).toEqual({})
    expect(connectionInput(f)).toEqual({ type: 'nextcloud', name: 'nextcloud', base_url: 'https://cloud.example.org', login_token: 'tok' })
    expect(connectionPatch({ base_url: 'https://cloud.example.org', username: 'ich' }, f)).toEqual({ login_token: 'tok' })
  })

  it('validates the create form per contract', () => {
    expect(validateConnection(form())).toEqual({})
    expect(validateConnection(form({ name: 'mit leerzeichen' })).name).toMatch(/Buchstaben/)
    expect(validateConnection(form({ name: 'x'.repeat(101) })).name).toBeDefined()
    expect(validateConnection(form({ name: '' })).name).toBeDefined()
    expect(validateConnection(form({ base_url: 'cloud.example.org' })).base_url).toMatch(/http/)
    expect(validateConnection(form({ base_url: '' })).base_url).toBeDefined()
    expect(validateConnection(form({ username: ' ' })).username).toBeDefined()
    expect(validateConnection(form({ secret: '' })).secret).toBeDefined()
    // GitHub: URL and username optional
    expect(validateConnection(form({ type: 'github', name: 'gh', base_url: '', username: '' }))).toEqual({})
    expect(validateConnection(form({ type: 'forgejo', base_url: '', username: '' }))).toEqual({ base_url: 'Bitte die Adresse eingeben.' })
  })

  it('does not require name/secret when editing', () => {
    expect(validateConnection(form({ name: '', secret: '' }), true)).toEqual({})
  })

  it('builds the create body without empty optionals and without trailing slash', () => {
    expect(connectionInput(form({ base_url: 'https://cloud.example.org/ ', name: ' nc ' }))).toEqual({
      type: 'nextcloud',
      name: 'nc',
      base_url: 'https://cloud.example.org',
      username: 'ich',
      secret: 'geheim',
    })
    expect(connectionInput(form({ type: 'github', name: 'gh', base_url: '', username: '' }))).toEqual({
      type: 'github',
      name: 'gh',
      secret: 'geheim',
    })
  })

  it('patches only changed fields; empty secret = unchanged', () => {
    const c = { base_url: 'https://cloud.example.org', username: 'ich' }
    expect(connectionPatch(c, form({ secret: '' }))).toEqual({})
    expect(connectionPatch(c, form({ secret: '', base_url: 'https://cloud.example.org/' }))).toEqual({})
    expect(connectionPatch(c, form({ secret: 'neu' }))).toEqual({ secret: 'neu' })
    expect(connectionPatch(c, form({ secret: '', base_url: 'https://neu.example.org', username: 'du' }))).toEqual({
      base_url: 'https://neu.example.org',
      username: 'du',
    })
    // username null from server, still empty in form → nothing sent
    expect(connectionPatch({ base_url: 'https://github.com', username: null }, form({ base_url: 'https://github.com', username: '', secret: '' }))).toEqual({})
  })
})

describe('connections api client', () => {
  afterEach(() => vi.unstubAllGlobals())
  token.value = 'tok'

  it('uses the contract routes, methods and bodies', async () => {
    const f = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) =>
      init?.method === 'DELETE' ? new Response(null, { status: 204 }) : new Response('{}', { status: 200 }),
    )
    vi.stubGlobal('fetch', f)
    await api.createConnection({ type: 'github', name: 'gh', secret: 's' })
    await api.updateConnection('my nc', { secret: 'x' })
    await api.testConnection('gh')
    await api.deleteConnection('gh')
    expect(f.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body])).toEqual([
      ['POST', '/api/v1/connections', '{"type":"github","name":"gh","secret":"s"}'],
      ['PATCH', '/api/v1/connections/my%20nc', '{"secret":"x"}'],
      ['POST', '/api/v1/connections/gh/test', undefined],
      ['DELETE', '/api/v1/connections/gh', undefined],
    ])
  })

  it('surfaces 409 on delete with the server message', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"Wird benutzt von: Projekt hermann-ai"}', { status: 409 })))
    await expect(api.deleteConnection('gh')).rejects.toMatchObject({ status: 409, detail: 'Wird benutzt von: Projekt hermann-ai' })
  })
})
