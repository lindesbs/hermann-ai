import type { McpServerInfo, McpServerInput, McpServerPatch, McpTransport } from './api'

export const TRANSPORT_LABEL: Record<McpTransport, string> = {
  stdio: 'Programm (stdio)',
  http: 'HTTP (Streamable HTTP)',
}

export interface McpForm {
  name: string
  transport: McpTransport
  command: string
  /** one argument per line */
  args: string
  /** KEY=VALUE per line; empty while editing = unchanged */
  env: string
  url: string
  /** empty while editing = unchanged */
  token: string
}

const lines = (s: string) =>
  s
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)

/** KEY=VALUE lines → object; returns the first invalid line as error. */
export function parseEnv(s: string): { env: Record<string, string>; error?: string } {
  const env: Record<string, string> = {}
  for (const line of lines(s)) {
    const i = line.indexOf('=')
    const key = i > 0 ? line.slice(0, i).trim() : ''
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) return { env, error: `Ungültige Zeile „${line.slice(0, 40)}“ – Format NAME=Wert.` }
    env[key] = line.slice(i + 1).trim()
  }
  return { env }
}

/** German validation (mirrors the server rules; the server checks again). */
export function validateMcp(f: McpForm, editing = false): Partial<Record<keyof McpForm, string>> {
  const e: Partial<Record<keyof McpForm, string>> = {}
  if (!editing && !/^[a-z0-9][a-z0-9-]{0,29}$/.test(f.name.trim()))
    e.name = 'Kleinbuchstaben, Ziffern und Bindestrich (max. 30 Zeichen).'
  if (f.transport === 'stdio' && !f.command.trim()) e.command = 'Bitte den Befehl eingeben, z. B. npx oder uvx.'
  if (f.transport === 'http' && !/^https?:\/\//.test(f.url.trim()))
    e.url = 'Die Adresse muss mit http:// oder https:// beginnen.'
  const env = parseEnv(f.env)
  if (env.error) e.env = env.error
  return e
}

export function mcpInput(f: McpForm): McpServerInput {
  const input: McpServerInput = { name: f.name.trim(), transport: f.transport }
  if (f.transport === 'stdio') {
    input.command = f.command.trim()
    input.args = lines(f.args)
    const { env } = parseEnv(f.env)
    if (Object.keys(env).length) input.env = env
  } else {
    input.url = f.url.trim()
    if (f.token.trim()) input.token = f.token.trim()
  }
  return input
}

/** PATCH body with only the changed fields. */
export function mcpPatch(s: McpServerInfo, f: McpForm): McpServerPatch {
  const patch: McpServerPatch = {}
  if (s.transport === 'stdio') {
    if (f.command.trim() !== (s.command ?? '')) patch.command = f.command.trim()
    const args = lines(f.args)
    if (args.join('\n') !== s.args.join('\n')) patch.args = args
    if (f.env.trim()) patch.env = parseEnv(f.env).env
  } else {
    if (f.url.trim() !== (s.url ?? '')) patch.url = f.url.trim()
    if (f.token.trim()) patch.token = f.token.trim()
  }
  return patch
}

/** New allowlist after toggling one tool. */
export function toggleAuto(s: McpServerInfo, tool: string, on: boolean): string[] {
  const rest = s.auto_tools.filter((t) => t !== tool)
  return on ? [...rest, tool] : rest
}
