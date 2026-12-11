<script setup lang="ts">
import { useVoice } from '../composables/useVoice'

const { ttsEnabled, voice, voices, speechMode } = useVoice()
</script>

<template>
  <fieldset class="voice-settings">
    <legend class="sr-only">Sprache</legend>
    <label class="check"><input v-model="ttsEnabled" type="checkbox" /> Antworten vorlesen</label>
    <label for="voice-select">Stimme</label>
    <select id="voice-select" v-model="voice" :disabled="voices.length === 0">
      <option value="">Standard</option>
      <option v-for="v in voices" :key="v.id" :value="v.id">{{ v.id }}{{ v.default ? ' (Standard)' : '' }}</option>
    </select>
    <small v-if="voices.length === 0">Keine Stimmen verfügbar (Sprachdienst nicht erreichbar?).</small>
    <label for="speech-mode-select">Nachbearbeitung der Spracheingabe</label>
    <select id="speech-mode-select" v-model="speechMode">
      <option value="clean">Bereinigt (Füllwörter und Versprecher entfernt)</option>
      <option value="raw">Roh (unverändert, am schnellsten)</option>
      <option value="structured">Stichpunkte</option>
      <option value="email">E-Mail</option>
    </select>
  </fieldset>
</template>
