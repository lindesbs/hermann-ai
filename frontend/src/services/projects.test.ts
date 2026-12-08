import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, type OutdatedDependency, type ProjectListItem, type ProjectSnapshotPoint, type RepoInfo, type SnapshotData } from './api'
import {
  bars,
  chatQuestion,
  filterProjects,
  filterRepos,
  historySeries,
  relativeTime,
  shouldPollProjects,
  sortOutdated,
  sortProjects,
  validateProject,
} from './projects'
import { token } from '../stores/auth'

const NOW = Date.parse('2026-12-08T12:00:00Z')
const ago = (sec: number) => new Date(NOW - sec * 1000).toISOString()

const project = (name: string, extra: Partial<ProjectListItem> = {}): ProjectListItem => ({
  id: name,
  name,
  description: null,
  local_path: `/src/${name}`,
  connection: null,
  repo: null,
  default_branch: 'main',
  knowledge_source_id: null,
  sync_status: 'idle',
  sync_error: null,
  last_synced_at: null,
  created_at: ago(0),
  summary: null,
  last_commit_at: null,
  open_issues: null,
  open_prs: null,
  uncommitted_count: null,
  outdated_count: null,
  stale: null,
  ...extra,
})

const dep = (name: string, severity: OutdatedDependency['severity']): OutdatedDependency => ({
  ecosystem: 'composer',
  name,
  current: '1.0.0',
  latest: '2.0.0',
  severity,
})

describe('project helpers', () => {
  it('formats relative times in German', () => {
    expect(relativeTime(ago(3 * 86400), NOW)).toBe('vor 3 Tagen')
    expect(relativeTime(ago(86400), NOW)).toBe('gestern')
    expect(relativeTime(ago(2 * 3600), NOW)).toBe('vor 2 Stunden')
    expect(relativeTime(ago(14 * 86400), NOW)).toBe('vor 2 Wochen')
    expect(relativeTime(ago(400 * 86400), NOW)).toBe('letztes Jahr')
    expect(relativeTime(ago(20), NOW)).toBe('gerade eben')
    expect(relativeTime('kaputt', NOW)).toBe('')
  })

  it('sorts outdated dependencies major first, then by name; tolerates null', () => {
    const sorted = sortOutdated([dep('b', 'patch'), dep('z', 'major'), dep('a', 'minor'), dep('c', 'major')])
    expect(sorted.map((d) => `${d.severity}:${d.name}`)).toEqual(['major:c', 'major:z', 'minor:a', 'patch:b'])
    expect(sortOutdated(null)).toEqual([])
    expect(sortOutdated(undefined)).toEqual([])
  })

  it('filters projects', () => {
    const list = [
      project('a', { stale: true }),
      project('b', { open_prs: 2 }),
      project('c', { outdated_count: 4, open_prs: 0 }),
      project('d'),
    ]
    expect(filterProjects(list, 'all')).toHaveLength(4)
    expect(filterProjects(list, 'stale').map((p) => p.name)).toEqual(['a'])
    expect(filterProjects(list, 'prs').map((p) => p.name)).toEqual(['b'])
    expect(filterProjects(list, 'updates').map((p) => p.name)).toEqual(['c'])
  })

  it('sorts projects by name or commit date, without date last', () => {
    const list = [
      project('Zeta', { last_commit_at: ago(10) }),
      project('alpha'),
      project('Beta', { last_commit_at: ago(1000) }),
    ]
    expect(sortProjects(list, 'name').map((p) => p.name)).toEqual(['alpha', 'Beta', 'Zeta'])
    expect(sortProjects(list, 'recent').map((p) => p.name)).toEqual(['Zeta', 'Beta', 'alpha'])
    expect(sortProjects(list, 'oldest').map((p) => p.name)).toEqual(['Beta', 'Zeta', 'alpha'])
  })

  it('polls only while a project is queued or syncing', () => {
    expect(shouldPollProjects([])).toBe(false)
    expect(shouldPollProjects([{ sync_status: 'idle' }, { sync_status: 'error' }, { sync_status: 'rate_limited' }])).toBe(false)
    expect(shouldPollProjects([{ sync_status: 'idle' }, { sync_status: 'queued' }])).toBe(true)
    expect(shouldPollProjects([{ sync_status: 'syncing' }])).toBe(true)
  })

  it('validates the project form', () => {
    const base = { name: 'X', local_path: '/src/x', connection: '', repo: '' }
    expect(validateProject(base)).toEqual({})
    expect(validateProject({ ...base, local_path: 'rel' }).local_path).toMatch(/absolut/)
    expect(validateProject({ ...base, local_path: '' }).local_path).toMatch(/Remote/)
    expect(validateProject({ ...base, local_path: '', connection: 'gh' })).toEqual({ repo: 'Bitte ein Repository auswählen.' })
    expect(validateProject({ ...base, local_path: '', connection: 'gh', repo: 'o/r' })).toEqual({})
    expect(validateProject({ ...base, name: ' ' }).name).toBeDefined()
  })

  it('filters repos case-insensitively by name and description', () => {
    const repo = (full_name: string, description: string | null = null) => ({ full_name, description }) as RepoInfo
    const repos = [repo('stefan/Hermann-AI'), repo('stefan/site', 'Contao Website'), repo('org/tool')]
    expect(filterRepos(repos, 'hermann').map((r) => r.full_name)).toEqual(['stefan/Hermann-AI'])
    expect(filterRepos(repos, 'contao').map((r) => r.full_name)).toEqual(['stefan/site'])
    expect(filterRepos(repos, '  ')).toHaveLength(3)
  })

  it('builds the chat question', () => {
    expect(chatQuestion('hermann-ai')).toBe('Wie ist der aktuelle Entwicklungsstand von hermann-ai?')
  })

  it('orders history chronologically and treats missing values as 0', () => {
    const pt = (created_at: string, commits_30d: number | null, open_issues: number | null) =>
      ({ id: created_at, created_at, commits_30d, open_issues }) as ProjectSnapshotPoint
    const points = [pt(ago(0), 5, null), pt(ago(200), 3, 2)]
    expect(historySeries(points, 'commits_30d').map((p) => p.value)).toEqual([3, 5])
    expect(historySeries(points, 'open_issues').map((p) => p.value)).toEqual([2, 0])
  })

  it('computes bar geometry inside the chart, zeros stay visible', () => {
    expect(bars([], 100, 50)).toEqual([])
    const b = bars([0, 5, 10], 90, 50)
    expect(b.map((r) => r.height)).toEqual([1, 25, 50])
    expect(b.every((r) => r.y + r.height === 50 && r.x >= 0 && r.x + r.width <= 90)).toBe(true)
    expect(bars([0, 0], 10, 10).map((r) => r.height)).toEqual([1, 1]) // no division by zero
  })
})

describe('snapshot null-safety', () => {
  // Same access paths as ProjectDetailView.
  const view = (data: SnapshotData | null) => ({
    outdated: sortOutdated(data?.dependencies?.outdated),
    items: (data?.remote?.items ?? []).filter((i) => i.kind === 'pr'),
    require: Object.entries(data?.stack?.composer?.require ?? {}),
    bundles: data?.stack?.symfony?.bundles ?? [],
    branches: data?.git?.branches ?? [],
  })

  it('handles a missing snapshot, remote null and a partial stack', () => {
    expect(view(null)).toEqual({ outdated: [], items: [], require: [], bundles: [], branches: [] })
    const partial = {
      git: { source: 'local', head_branch: 'main', head_commit: null, branches: null, commits_30d: 0, last_commit_at: null, uncommitted: null },
      remote: null,
      stack: { languages: ['php'], composer: { name: 'a/b' }, pyproject: null, symfony: null, contao: null },
      dependencies: { outdated: null, checked_at: null, error: 'Packagist nicht erreichbar' },
      stale: false,
      stale_days: null,
    } as SnapshotData
    expect(view(partial)).toEqual({ outdated: [], items: [], require: [], bundles: [], branches: [] })
  })
})

describe('projects api client', () => {
  afterEach(() => vi.unstubAllGlobals())

  token.value = 'tok'
  const stub = (body: unknown = [], status = 200) => {
    const f = vi.fn().mockImplementation(async () =>
      status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body), { status }),
    )
    vi.stubGlobal('fetch', f)
    return f
  }

  it('uses the contract routes, methods and bodies', async () => {
    const f = stub({})
    await api.listConnections()
    await api.listRepos('git hub')
    await api.listProjects()
    await api.getProject('p 1')
    await api.createProject({ name: 'N', local_path: '/src/n', connection: 'gh', repo: 'o/r', index_docs: false })
    await api.updateProject('p1', { description: null, repo: 'o/x' })
    await api.projectStatus('p1')
    await api.projectSnapshots('p1')
    await api.projectSnapshots('p1', 90)
    await api.projectIssues('p1')
    await api.projectIssues('p1', 'pr')
    await api.syncProject('p1')
    stub(null, 204)
    await api.deleteProject('p1')

    expect(f.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body])).toEqual([
      ['GET', '/api/v1/connections', undefined],
      ['GET', '/api/v1/connections/git%20hub/repos', undefined],
      ['GET', '/api/v1/projects', undefined],
      ['GET', '/api/v1/projects/p%201', undefined],
      ['POST', '/api/v1/projects', '{"name":"N","local_path":"/src/n","connection":"gh","repo":"o/r","index_docs":false}'],
      ['PATCH', '/api/v1/projects/p1', '{"description":null,"repo":"o/x"}'],
      ['GET', '/api/v1/projects/p1/status', undefined],
      ['GET', '/api/v1/projects/p1/snapshots?limit=30', undefined],
      ['GET', '/api/v1/projects/p1/snapshots?limit=90', undefined],
      ['GET', '/api/v1/projects/p1/issues?state=open', undefined],
      ['GET', '/api/v1/projects/p1/issues?state=open&kind=pr', undefined],
      ['POST', '/api/v1/projects/p1/sync', undefined],
    ])
    const del = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]
    expect([del[1].method, del[0]]).toEqual(['DELETE', '/api/v1/projects/p1'])
    expect(f.mock.calls[0][1].headers.get('Authorization')).toBe('Bearer tok')
  })

  it('surfaces 409/422 details as ApiError', async () => {
    stub({ detail: 'Ein Projekt mit diesem Namen gibt es schon.' }, 409)
    await expect(api.createProject({ name: 'N', local_path: '/x' })).rejects.toMatchObject({
      status: 409,
      detail: 'Ein Projekt mit diesem Namen gibt es schon.',
    })
    stub({ detail: 'Kein Git-Repository.' }, 422)
    await expect(api.createProject({ name: 'N', local_path: '/x' })).rejects.toMatchObject({ status: 422 })
  })
})
