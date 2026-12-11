import type {
  EmailChannelSettings,
  NextcloudChannelSettings,
  NotificationChannel,
  NotificationChannelInput,
  NotificationLevel,
} from './api'

/** Form state for one channel (all strings, like the inputs). */
export interface ChannelForm {
  enabled: boolean
  min_level: NotificationLevel
  host: string
  port: string
  security: EmailChannelSettings['security']
  username: string
  password: string
  from_addr: string
  to_addr: string
  connection: string
  method: NextcloudChannelSettings['method']
  target: string
}

export function channelForm(c: NotificationChannel | undefined): ChannelForm {
  const s = (c?.settings ?? {}) as Partial<EmailChannelSettings & NextcloudChannelSettings>
  return {
    enabled: c?.enabled ?? false,
    min_level: c?.min_level ?? 'info',
    host: s.host ?? '',
    port: String(s.port ?? 587),
    security: s.security ?? 'starttls',
    username: s.username ?? '',
    password: '',
    from_addr: s.from_addr ?? '',
    to_addr: s.to_addr ?? '',
    connection: s.connection ?? '',
    method: s.method ?? 'talk',
    target: s.target ?? '',
  }
}

/** German validation (the server checks again); null = ok. */
export function validateChannel(kind: 'email' | 'nextcloud', f: ChannelForm): string | null {
  if (kind === 'email') {
    if (!f.host.trim()) return 'Bitte den SMTP-Server angeben.'
    const port = Number(f.port)
    if (!Number.isInteger(port) || port < 1 || port > 65535) return 'Der Port muss zwischen 1 und 65535 liegen.'
    if (!f.from_addr.includes('@') || !f.to_addr.includes('@')) return 'Bitte Absender und Empfänger als E-Mail-Adresse angeben.'
    return null
  }
  if (!f.connection) return 'Bitte eine Nextcloud-Verbindung wählen.'
  if (f.method === 'talk' && !f.target.trim()) return 'Für Talk bitte den Nextcloud-Benutzer angeben, der die Nachricht bekommen soll.'
  return null
}

/** PUT body; an empty password field means "unchanged". */
export function channelInput(kind: 'email' | 'nextcloud', f: ChannelForm): NotificationChannelInput {
  const base = { enabled: f.enabled, min_level: f.min_level }
  if (kind === 'nextcloud')
    return { ...base, settings: { connection: f.connection, method: f.method, target: f.target.trim() || null } }
  const input: NotificationChannelInput = {
    ...base,
    settings: {
      host: f.host.trim(),
      port: Number(f.port),
      security: f.security,
      username: f.username.trim() || null,
      from_addr: f.from_addr.trim(),
      to_addr: f.to_addr.trim(),
    },
  }
  if (f.password) input.password = f.password
  return input
}
