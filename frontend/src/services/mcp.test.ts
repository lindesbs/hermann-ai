import { describe, expect, it } from 'vitest'
import type { McpServerInfo } from './api'
import { mcpInput, mcpPatch, type McpForm, parseEnv, toggleAuto, validateMcp } from './mcp'

const form = (extra: Partial<McpForm> = {}): McpForm => ({
  name: 'dateien',
  transport: 'stdio',
  command: 'npx',
  args: '-y\n @modelcontextprotocol/server-filesystem \n\n/home/ich',
  env: '',
  url: '',
  token: '',
  ...extra,
})

const server: McpServerInfo = {
  name: 'dateien',
  transport: 'stdio',
  command: 'npx',
  args: ['-y', '@modelcontextprotocol/server-filesystem', '/home/ich'],
  url: null,
  env_keys: ['API_KEY'],
  has_token: false,
  enabled: true,
  auto_tools: ['read_file'],
  tools: [],
  tool_count: 0,
  status: 'ok',
  last_error: null,
  last_check_at: null,
}

describe('mcp helpers', () => {
  it('validates the form', () => {
    expect(validateMcp(form())).toEqual({})
    expect(validateMcp(form({ name: 'Mit_Unterstrich' })).name).toBeDefined()
    expect(validateMcp(form({ name: '' }), true)).toEqual({})
    expect(validateMcp(form({ command: ' ' })).command).toBeDefined()
    expect(validateMcp(form({ transport: 'http', url: 'example.org' })).url).toMatch(/http/)
    expect(validateMcp(form({ env: 'kein gleichheitszeichen' })).env).toMatch(/NAME=Wert/)
  })

  it('parses env lines', () => {
    expect(parseEnv('A=1\n B_2 = x=y \n')).toEqual({ env: { A: '1', B_2: 'x=y' } })
    expect(parseEnv('=1').error).toBeDefined()
  })

  it('builds create bodies per transport', () => {
    expect(mcpInput(form({ env: 'API_KEY=geheim' }))).toEqual({
      name: 'dateien',
      transport: 'stdio',
      command: 'npx',
      args: ['-y', '@modelcontextprotocol/server-filesystem', '/home/ich'],
      env: { API_KEY: 'geheim' },
    })
    expect(mcpInput(form({ transport: 'http', url: ' https://mcp.example.org/mcp ', token: '' }))).toEqual({
      name: 'dateien',
      transport: 'http',
      url: 'https://mcp.example.org/mcp',
    })
  })

  it('patches only changed fields; empty env/token stay unchanged', () => {
    expect(mcpPatch(server, form())).toEqual({})
    expect(mcpPatch(server, form({ command: 'uvx', env: 'API_KEY=neu' }))).toEqual({
      command: 'uvx',
      env: { API_KEY: 'neu' },
    })
  })

  it('toggles the allowlist', () => {
    expect(toggleAuto(server, 'list_dir', true)).toEqual(['read_file', 'list_dir'])
    expect(toggleAuto(server, 'read_file', false)).toEqual([])
  })
})
