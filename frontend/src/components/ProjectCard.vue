<script setup lang="ts">
import type { ProjectListItem } from '../services/api'
import { formatDate } from '../services/memory'
import { isSyncing, relativeTime, SYNC_LABEL } from '../services/projects'

defineProps<{ project: ProjectListItem }>()
const emit = defineEmits<{ sync: []; edit: []; delete: [] }>()

const n = (v: number | null) => (v == null ? '–' : v)
</script>

<template>
  <article class="memory-card source-card project-card">
    <header>
      <h3><RouterLink :to="`/projekte/${project.id}`">{{ project.name }}</RouterLink></h3>
      <span v-if="project.stale" class="status stale">lange inaktiv</span>
      <span class="status" :class="project.sync_status" role="status">
        {{ SYNC_LABEL[project.sync_status] ?? project.sync_status }}
      </span>
    </header>
    <p v-if="project.description" class="content">{{ project.description }}</p>
    <p class="source-path muted">
      <template v-if="project.local_path">Lokal: <code>{{ project.local_path }}</code></template>
      <template v-if="project.local_path && project.repo"> · </template>
      <template v-if="project.repo">{{ project.connection }}: <code>{{ project.repo }}</code></template>
    </p>
    <p class="source-stats">
      Letzter Commit:
      <time v-if="project.last_commit_at" :datetime="project.last_commit_at" :title="formatDate(project.last_commit_at)">
        {{ relativeTime(project.last_commit_at) }}
      </time>
      <template v-else>unbekannt</template>
    </p>
    <ul class="counters" aria-label="Kennzahlen">
      <li><strong>{{ n(project.open_issues) }}</strong> offene Issues</li>
      <li><strong>{{ n(project.open_prs) }}</strong> offene PRs</li>
      <li :class="{ 'warn-text': (project.uncommitted_count ?? 0) > 0 }">
        <strong>{{ n(project.uncommitted_count) }}</strong> uncommitted Änderungen
      </li>
      <li :class="{ 'warn-text': (project.outdated_count ?? 0) > 0 }">
        <strong>{{ n(project.outdated_count) }}</strong> veraltete Abhängigkeiten
      </li>
    </ul>
    <p v-if="project.sync_error" class="error source-error">{{ project.sync_error }}</p>
    <footer>
      <small class="muted">
        Zuletzt synchronisiert: {{ project.last_synced_at ? formatDate(project.last_synced_at) : 'noch nie' }}
      </small>
      <span class="actions">
        <button type="button" :disabled="isSyncing(project.sync_status)" @click="emit('sync')">Synchronisieren</button>
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Entfernen</button>
      </span>
    </footer>
  </article>
</template>
