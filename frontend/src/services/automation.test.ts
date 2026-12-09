import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, type AppNotification, type WorkflowKind } from './api'
import {
  badgeText,
  buildParams,
  countUnread,
  cronToText,
  initialParams,
  markAllRead,
  paramFields,
  replaceById,
  sameParams,
  shouldPollWorkflows,
  validateWorkflow,
} from './automation'
import { token } from '../stores/auth'

describe('cronToText', () => {
  it('renders the contract default schedules', () => {
    expect(cronToText('0 7 * * *')).toBe('täglich 07:00')
    expect(cronToText('0 8 * * 1')).toBe('montags 08:00')
    expect(cronToText('0 * * * *')).toBe('stündlich')
    expect(cronToText('0 18 * * *')).toBe('täglich 18:00')
    expect(cronToText('0 9 * * 1')).toBe('montags 09:00')
    expect(cronToText('0 17 * * *')).toBe('täglich 17:00')
    expect(cronToText('0 20 * * *')).toBe('täglich 20:00')
  })

  it('handles common variants', () => {
    expect(cronToText('30 6 * * 1-5')).toBe('werktags 06:30')
    expect(cronToText('0 10 * * 0')).toBe('sonntags 10:00')
    expect(cronToText('0 10 * * 7')).toBe('sonntags 10:00')
    expect(cronToText('0 10 * * 6,0')).toBe('am Wochenende 10:00')
    expect(cronToText('5 12 * * 1,3,5')).toBe('montags, mittwochs und freitags 12:05')
    expect(cronToText('15 * * * *')).toBe('stündlich um :15')
    expect(cronToText('*/15 * * * *')).toBe('alle 15 Minuten')
    expect(cronToText('* * * * *')).toBe('jede Minute')
    expect(cronToText('0 */2 * * *')).toBe('alle 2 Stunden')
    expect(cronToText('0 9 1 * *')).toBe('monatlich am 1. um 09:00')
    expect(cronToText('  0   7 * * *  ')).toBe('täglich 07:00')
  })

  it('falls back to the raw expression', () => {
    expect(cronToText('0 7 * 1 *')).toBe('0 7 * 1 *')
    expect(cronToText('0 7-9 * * *')).toBe('0 7-9 * * *')
    expect(cronToText('0 25 * * *')).toBe('0 25 * * *')
    expect(cronToText('0 7 * * MON')).toBe('0 7 * * MON')
    expect(cronToText('kaputt')).toBe('kaputt')
    expect(cronToText('0 7 1 * 1')).toBe('0 7 1 * 1')
  })
})

describe('workflow params', () => {
  const kind = (properties: WorkflowKind['params_schema']['properties']) => ({ params_schema: { properties } })
  const schema = kind({
    project_ids: { type: 'array', title: 'Project Ids', default: [] },
    only_major: { type: 'boolean', title: 'Only Major', default: false },
    include_due_today: { type: 'boolean', default: true },
    weird: { type: 'string' },
  })

  it('derives fields from the JSON schema', () => {
    expect(paramFields(schema)).toEqual([
      { key: 'project_ids', type: 'projects', label: 'Projekte' },
      { key: 'only_major', type: 'boolean', label: 'Nur neue Major-Versionen melden', default: false },
      { key: 'include_due_today', type: 'boolean', label: 'Auch heute fällige Aufgaben', default: true },
    ])
    expect(paramFields(kind({ source_ids: {} }))).toEqual([{ key: 'source_ids', type: 'sources', label: 'Quellen' }])
    expect(paramFields({ params_schema: {} })).toEqual([])
    expect(paramFields(undefined)).toEqual([])
  })

  it('prefills from existing params, else defaults', () => {
    const fields = paramFields(schema)
    expect(initialParams(fields)).toEqual({ project_ids: [], only_major: false, include_due_today: true })
    expect(initialParams(fields, { project_ids: ['a'], only_major: true, weird: 'x' })).toEqual({
      project_ids: ['a'],
      only_major: true,
      include_due_today: true,
    })
  })

  it('builds clean request params', () => {
    const fields = paramFields(schema)
    expect(buildParams(fields, { project_ids: ['a', 'b', 'a'], only_major: 'yes', extra: 1 })).toEqual({
      project_ids: ['a', 'b'],
      only_major: false,
      include_due_today: false,
    })
    expect(buildParams([], { x: 1 })).toEqual({})
    expect(sameParams({ a: 1, b: [1] }, { b: [1], a: 1 })).toBe(true)
    expect(sameParams({ a: [] }, { a: ['x'] })).toBe(false)
  })

  it('validates name and schedule shape', () => {
    expect(validateWorkflow({ name: 'X', schedule: '0 7 * * *' })).toEqual({})
    expect(validateWorkflow({ name: ' ', schedule: '0 7 * * *' }).name).toBeDefined()
    expect(validateWorkflow({ name: 'x'.repeat(101), schedule: '0 7 * * *' }).name).toMatch(/100/)
    expect(validateWorkflow({ name: 'X', schedule: '0 7 * *' }).schedule).toMatch(/5 Feldern/)
  })

  it('polls only while a last run is queued or running', () => {
    const run = (status: 'queued' | 'running' | 'ok' | 'error') => ({ last_run: { status } }) as never
    expect(shouldPollWorkflows([{ last_run: null }, run('ok'), run('error')])).toBe(false)
    expect(shouldPollWorkflows([run('ok'), run('queued')])).toBe(true)
    expect(shouldPollWorkflows([run('running')])).toBe(true)
  })
})

describe('notification helpers', () => {
  const n = (id: string, read_at: string | null = null) => ({ id, read_at, title: id }) as AppNotification

  it('counts, replaces and marks all read', () => {
    const list = [n('a'), n('b', '2026-12-08T10:00:00Z'), n('c')]
    expect(countUnread(list)).toBe(2)
    const replaced = replaceById(list, n('a', '2026-12-08T11:00:00Z'))
    expect(countUnread(replaced)).toBe(1)
    expect(replaced.map((x) => x.id)).toEqual(['a', 'b', 'c'])
    const all = markAllRead(list, 'T')
    expect(countUnread(all)).toBe(0)
    expect(all[1].read_at).toBe('2026-12-08T10:00:00Z') // keeps existing timestamps
  })

  it('formats the badge', () => {
    expect(badgeText(0)).toBe('')
    expect(badgeText(3)).toBe('3')
    expect(badgeText(120)).toBe('99+')
  })
})

describe('automation api client', () => {
  afterEach(() => vi.unstubAllGlobals())
  token.value = 'tok'
  const stub = (body: unknown = {}, status = 200) => {
    const f = vi.fn().mockImplementation(async () =>
      status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body), { status }),
    )
    vi.stubGlobal('fetch', f)
    return f
  }

  it('uses the contract routes, methods and bodies', async () => {
    const f = stub()
    await api.workflowKinds()
    await api.listWorkflows()
    await api.createWorkflow({ kind: 'git_watch', name: 'G', schedule: '0 * * * *', params: { project_ids: [] }, enabled: true })
    await api.updateWorkflow('w 1', { enabled: false })
    await api.runWorkflow('w1')
    await api.workflowRuns('w1')
    await api.workflowRuns('w1', 1)
    await api.listNotifications()
    await api.listNotifications(true, 10)
    await api.unreadCount()
    await api.markNotificationRead('n1')
    await api.markAllNotificationsRead()
    await api.toolPermissions()
    await api.setToolPermission('create_task', 'auto')
    expect(f.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body])).toEqual([
      ['GET', '/api/v1/workflow-kinds', undefined],
      ['GET', '/api/v1/workflows', undefined],
      ['POST', '/api/v1/workflows', '{"kind":"git_watch","name":"G","schedule":"0 * * * *","params":{"project_ids":[]},"enabled":true}'],
      ['PATCH', '/api/v1/workflows/w%201', '{"enabled":false}'],
      ['POST', '/api/v1/workflows/w1/run', undefined],
      ['GET', '/api/v1/workflows/w1/runs?limit=20', undefined],
      ['GET', '/api/v1/workflows/w1/runs?limit=1', undefined],
      ['GET', '/api/v1/notifications?limit=50', undefined],
      ['GET', '/api/v1/notifications?unread=true&limit=10', undefined],
      ['GET', '/api/v1/notifications/unread-count', undefined],
      ['POST', '/api/v1/notifications/n1/read', undefined],
      ['POST', '/api/v1/notifications/read-all', undefined],
      ['GET', '/api/v1/tool-permissions', undefined],
      ['PUT', '/api/v1/tool-permissions/create_task', '{"mode":"auto"}'],
    ])
    const d = stub(null, 204)
    await api.deleteWorkflow('w1')
    await api.deleteNotification('n1')
    expect(d.mock.calls.map(([url, init]) => [init.method, url])).toEqual([
      ['DELETE', '/api/v1/workflows/w1'],
      ['DELETE', '/api/v1/notifications/n1'],
    ])
  })

  it('surfaces 422 details, also FastAPI validation lists', async () => {
    stub({ detail: 'Ungültiger Cron-Ausdruck.' }, 422)
    await expect(api.createWorkflow({ kind: 'x', name: 'y' })).rejects.toMatchObject({ status: 422, detail: 'Ungültiger Cron-Ausdruck.' })
    stub({ detail: [{ loc: ['body', 'name'], msg: 'zu lang' }, { loc: ['body'], msg: 'kaputt' }] }, 422)
    await expect(api.createWorkflow({ kind: 'x', name: 'y' })).rejects.toMatchObject({ detail: 'zu lang; kaputt' })
    stub({ detail: 'Läuft bereits.' }, 409)
    await expect(api.runWorkflow('w1')).rejects.toMatchObject({ status: 409 })
  })
})
