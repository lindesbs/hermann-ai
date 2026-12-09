<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import TokenDialog from './components/TokenDialog.vue'
import NotificationBell from './components/NotificationBell.vue'
import { useChat } from './composables/useChat'
import { useVoice } from './composables/useVoice'
import { forgetToken, tokenRequired } from './stores/auth'

const { pending, refreshConversations, refreshPending } = useChat()
const { loadVoices } = useVoice()
const showPending = ref(false)
const route = useRoute()
const inMemory = computed(() => route.path.startsWith('/gedaechtnis'))
const inKnowledge = computed(() => route.path.startsWith('/wissen'))
const inProjects = computed(() => route.path.startsWith('/projekte'))
const inAutomation = computed(() => route.path.startsWith('/automatisierung'))
const inSettings = computed(() => route.path.startsWith('/einstellungen'))
const inChat = computed(
  () => !inMemory.value && !inKnowledge.value && !inProjects.value && !inAutomation.value && !inSettings.value,
)

async function loadAll() {
  if (tokenRequired.value) return
  await Promise.all([refreshConversations(), refreshPending(), loadVoices()])
}
onMounted(loadAll)

function logout() {
  if (confirm('Gespeichertes Token aus diesem Browser entfernen?')) forgetToken()
}
</script>

<template>
  <header class="topbar">
    <h1>Hermann</h1>
    <nav class="main-nav" aria-label="Bereiche">
      <RouterLink to="/" :class="{ active: inChat }" :aria-current="inChat ? 'page' : undefined">Chat</RouterLink>
      <RouterLink to="/gedaechtnis" :class="{ active: inMemory }" :aria-current="inMemory ? 'page' : undefined">
        Gedächtnis
      </RouterLink>
      <RouterLink to="/wissen" :class="{ active: inKnowledge }" :aria-current="inKnowledge ? 'page' : undefined">
        Wissen
      </RouterLink>
      <RouterLink to="/projekte" :class="{ active: inProjects }" :aria-current="inProjects ? 'page' : undefined">
        Projekte
      </RouterLink>
      <RouterLink
        to="/automatisierung"
        :class="{ active: inAutomation }"
        :aria-current="inAutomation ? 'page' : undefined"
      >
        Automatisierung
      </RouterLink>
      <RouterLink to="/einstellungen" :class="{ active: inSettings }" :aria-current="inSettings ? 'page' : undefined">
        Einstellungen
      </RouterLink>
    </nav>
    <div class="topbar-actions">
      <div class="popover-anchor">
        <button
          type="button"
          :aria-expanded="showPending"
          aria-controls="pending-list"
          :aria-label="`Offene Freigaben: ${pending.length}`"
          @click="showPending = !showPending"
        >
          Freigaben <span class="badge" :class="{ active: pending.length > 0 }">{{ pending.length }}</span>
        </button>
        <div v-if="showPending" id="pending-list" class="popover">
          <p v-if="pending.length === 0">Keine offenen Freigaben.</p>
          <ul v-else>
            <li v-for="a in pending" :key="a.id">
              <RouterLink v-if="a.conversation_id" :to="`/c/${a.conversation_id}`" @click="showPending = false">
                {{ a.summary }}
              </RouterLink>
              <span v-else>{{ a.summary }} <small>(aus Workflow – siehe Benachrichtigungen)</small></span>
              <small>{{ a.tool }} · {{ new Date(a.created_at).toLocaleString('de-DE') }}</small>
            </li>
          </ul>
        </div>
      </div>
      <NotificationBell />
      <button type="button" title="Gespeichertes Token aus diesem Browser entfernen" @click="logout">Abmelden</button>
    </div>
  </header>
  <RouterView />
  <TokenDialog @saved="loadAll" />
</template>
