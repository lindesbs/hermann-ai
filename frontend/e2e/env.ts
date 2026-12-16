import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

export const BACKEND = resolve(import.meta.dirname, '../../backend')
export const DIR = '/tmp/hermann-e2e'
export const SMTP_PORT = 2525

function envFile(name: string): Record<string, string> {
  const text = readFileSync(`${BACKEND}/${name}`, 'utf8')
  return Object.fromEntries(
    text
      .split('\n')
      .filter((l) => l.includes('=') && !l.startsWith('#'))
      .map((l) => [l.slice(0, l.indexOf('=')).trim(), l.slice(l.indexOf('=') + 1).trim()]),
  )
}

const nc = envFile('.env.nctest')
const fj = envFile('.env.fjtest')
export const NC = {
  url: nc.HERMANN_TEST_NC_URL,
  user: nc.HERMANN_TEST_NC_USER,
  password: nc.HERMANN_TEST_NC_PASSWORD, // App-Passwort
  // Web-Anmeldung (3.4) geht nur mit dem echten Passwort; Standard aus docker-compose.yml (nextcloud-test)
  loginPassword: nc.HERMANN_TEST_NC_LOGIN_PASSWORD ?? 'hermann-test-admin',
}
export const FJ = { url: fj.HERMANN_TEST_FJ_URL, user: fj.HERMANN_TEST_FJ_USER, token: fj.HERMANN_TEST_FJ_TOKEN }

/** Aufgabenkalender für 6.x (der Standardkalender der Testinstanz kann keine Aufgaben). */
export const TASK_CAL = `${NC.url}/remote.php/dav/calendars/${NC.user}/e2e-aufgaben/`
export const ncAuth = { Authorization: `Basic ${Buffer.from(`${NC.user}:${NC.password}`).toString('base64')}` }
