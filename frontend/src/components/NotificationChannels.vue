<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, ApiError, type ChannelKind, type ConnectionInfo, type NotificationChannel } from '../services/api'
import { channelForm, channelInput, validateChannel, type ChannelForm } from '../services/notifications'
import { tokenRequired } from '../stores/auth'

const KINDS: { kind: ChannelKind; label: string }[] = [
  { kind: 'email', label: 'E-Mail' },
  { kind: 'nextcloud', label: 'Nextcloud' },
]

const channels = ref<NotificationChannel[]>([])
const ncConnections = ref<ConnectionInfo[]>([])
const forms = reactive<Record<ChannelKind, ChannelForm>>({ email: channelForm(undefined), nextcloud: channelForm(undefined) })
const status = reactive<Record<ChannelKind, { error: string; info: string; busy: boolean }>>({
  email: { error: '', info: '', busy: false },
  nextcloud: { error: '', info: '', busy: false },
})
const loaded = ref(false)
const loadError = ref('')
const passwordSet = computed(() => channels.value.find((c) => c.kind === 'email')?.password_set ?? false)

const msg = (e: unknown) => (e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e))

async function load() {
  if (tokenRequired.value) return
  try {
    const [chs, conns] = await Promise.all([api.notificationChannels(), api.listConnections()])
    channels.value = chs
    ncConnections.value = conns.filter((c) => c.type === 'nextcloud')
    for (const { kind } of KINDS) forms[kind] = channelForm(chs.find((c) => c.kind === kind))
    loaded.value = true
    loadError.value = ''
  } catch (e) {
    loadError.value = `Benachrichtigungs-Einstellungen konnten nicht geladen werden: ${msg(e)}`
  }
}
void load()
watch(tokenRequired, (required) => {
  if (!required) void load()
})

async function save(kind: ChannelKind) {
  const s = status[kind]
  s.info = ''
  s.error = validateChannel(kind, forms[kind]) ?? ''
  if (s.error) return
  s.busy = true
  try {
    const saved = await api.saveNotificationChannel(kind, channelInput(kind, forms[kind]))
    channels.value = channels.value.map((c) => (c.kind === kind ? saved : c))
    forms[kind].password = ''
    s.info = 'Gespeichert.'
  } catch (e) {
    s.error = `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    s.busy = false
  }
}

async function test(kind: ChannelKind) {
  const s = status[kind]
  s.info = ''
  s.error = ''
  s.busy = true
  try {
    const r = await api.testNotificationChannel(kind)
    if (r.ok) s.info = 'Testnachricht gesendet.'
    else s.error = r.error ?? 'Testnachricht fehlgeschlagen.'
  } catch (e) {
    s.error = msg(e)
  } finally {
    s.busy = false
  }
}
</script>

<template>
  <div class="notification-channels">
    <p class="muted">
      Benachrichtigungen erscheinen immer hier in der Glocke. Zusätzlich kann Hermann sie per E-Mail oder über Nextcloud
      schicken. Erst speichern, dann „Testnachricht senden“.
    </p>
    <p v-if="loadError" class="error" role="alert">{{ loadError }}</p>
    <p v-else-if="!loaded" class="muted" role="status">Lade…</p>
    <template v-else>
      <form v-for="{ kind, label } in KINDS" :key="kind" class="channel-form" @submit.prevent="save(kind)">
        <fieldset>
          <legend>{{ label }}</legend>
          <label class="check"><input v-model="forms[kind].enabled" type="checkbox" /> Aktiv</label>
          <label :for="`${kind}-level`">Mindest-Stufe</label>
          <select :id="`${kind}-level`" v-model="forms[kind].min_level">
            <option value="info">Alle (Info und Warnung)</option>
            <option value="warning">Nur Warnungen</option>
          </select>

          <template v-if="kind === 'email'">
            <label for="smtp-host">SMTP-Server</label>
            <input id="smtp-host" v-model="forms.email.host" autocomplete="off" placeholder="smtp.example.org" />
            <label for="smtp-port">Port</label>
            <input id="smtp-port" v-model="forms.email.port" inputmode="numeric" />
            <label for="smtp-security">Verschlüsselung</label>
            <select id="smtp-security" v-model="forms.email.security">
              <option value="starttls">STARTTLS (meist Port 587)</option>
              <option value="ssl">SSL/TLS (meist Port 465)</option>
              <option value="none">Keine (nur im lokalen Netz)</option>
            </select>
            <label for="smtp-user">Benutzer (leer = ohne Anmeldung)</label>
            <input id="smtp-user" v-model="forms.email.username" autocomplete="off" />
            <label for="smtp-password">Passwort</label>
            <input
              id="smtp-password"
              v-model="forms.email.password"
              type="password"
              autocomplete="new-password"
              :placeholder="passwordSet ? 'gespeichert – leer lassen = unverändert' : ''"
            />
            <label for="smtp-from">Absender</label>
            <input id="smtp-from" v-model="forms.email.from_addr" type="email" placeholder="hermann@example.org" />
            <label for="smtp-to">Empfänger</label>
            <input id="smtp-to" v-model="forms.email.to_addr" placeholder="ich@example.org" />
          </template>

          <template v-else>
            <label for="nc-connection">Verbindung</label>
            <select id="nc-connection" v-model="forms.nextcloud.connection">
              <option value="" disabled>Bitte wählen</option>
              <option v-for="c in ncConnections" :key="c.name" :value="c.name">{{ c.name }} ({{ c.username }})</option>
            </select>
            <small v-if="ncConnections.length === 0">Noch keine Nextcloud-Verbindung – oben unter „Verbindungen“ anlegen.</small>
            <label for="nc-method">Zustellung</label>
            <select id="nc-method" v-model="forms.nextcloud.method">
              <option value="talk">Talk-Nachricht (empfohlen)</option>
              <option value="notification">Nextcloud-Benachrichtigung (nur mit Administrator-Konto)</option>
            </select>
            <label for="nc-target">Empfänger (Nextcloud-Benutzer)</label>
            <input
              id="nc-target"
              v-model="forms.nextcloud.target"
              autocomplete="off"
              :placeholder="forms.nextcloud.method === 'notification' ? 'leer = Benutzer der Verbindung' : ''"
            />
            <small v-if="forms.nextcloud.method === 'talk'">
              Hermann schreibt dem Empfänger eine Talk-Nachricht (App „Talk“ muss installiert sein). Das geht nicht an das
              eigene Konto – die Verbindung braucht dafür ein eigenes Nextcloud-Konto für Hermann.
            </small>
          </template>

          <p v-if="status[kind].error" class="error" role="alert">{{ status[kind].error }}</p>
          <p v-if="status[kind].info" class="muted" role="status">{{ status[kind].info }}</p>
          <div class="actions">
            <button type="submit" class="primary" :disabled="status[kind].busy">Speichern</button>
            <button
              type="button"
              :disabled="status[kind].busy || !channels.find((c) => c.kind === kind)?.settings"
              @click="test(kind)"
            >
              Testnachricht senden
            </button>
          </div>
        </fieldset>
      </form>
    </template>
  </div>
</template>

<style scoped>
.channel-form fieldset {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  margin-bottom: 1rem;
}
.channel-form .actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.5rem;
}
</style>
