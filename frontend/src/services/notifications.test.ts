import { describe, expect, it } from 'vitest'
import { channelForm, channelInput, validateChannel } from './notifications'

describe('notification channel helpers', () => {
  it('builds the e-mail body, empty password = unchanged', () => {
    const f = { ...channelForm(undefined), enabled: true, host: ' smtp.example.org ', port: '465', security: 'ssl' as const,
      from_addr: 'h@example.org', to_addr: 'a@example.org' }
    expect(validateChannel('email', f)).toBeNull()
    const input = channelInput('email', f)
    expect(input.settings).toEqual({ host: 'smtp.example.org', port: 465, security: 'ssl', username: null,
      from_addr: 'h@example.org', to_addr: 'a@example.org' })
    expect('password' in input).toBe(false)
    expect(channelInput('email', { ...f, password: 'pw' }).password).toBe('pw')
    expect(validateChannel('email', { ...f, port: '0' })).toMatch(/Port/)
    expect(validateChannel('email', { ...f, host: '' })).toMatch(/SMTP/)
  })

  it('validates Nextcloud and fills the form from saved settings', () => {
    const f = channelForm({ kind: 'nextcloud', enabled: true, min_level: 'warning', password_set: false,
      settings: { connection: 'nc', method: 'talk', target: null } })
    expect(f.min_level).toBe('warning')
    expect(validateChannel('nextcloud', f)).toMatch(/Benutzer/)
    expect(validateChannel('nextcloud', { ...f, method: 'notification' })).toBeNull()
    expect(channelInput('nextcloud', { ...f, target: ' anna ' }).settings).toEqual({ connection: 'nc', method: 'talk', target: 'anna' })
  })
})
