<script setup lang="ts">
import { useVoice } from '../composables/useVoice'

const emit = defineEmits<{ transcribed: [text: string] }>()
const { supported, recording, transcribing, start, stop } = useVoice()

// Hold = push-to-talk; a short tap (or keyboard Enter/Space) toggles recording on/off.
const TAP_MS = 350
let pressedAt = 0
let toggleMode = false

async function finish() {
  toggleMode = false
  const text = await stop()
  if (text) emit('transcribed', text)
}

function onPointerDown(e: PointerEvent) {
  if (e.button !== 0) return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  if (toggleMode && recording.value) {
    void finish()
    return
  }
  toggleMode = false
  pressedAt = performance.now()
  void start()
}

function onPointerUp() {
  if (!pressedAt) return
  const held = performance.now() - pressedAt
  pressedAt = 0
  if (held < TAP_MS) toggleMode = true
  else void finish()
}

function onClick(e: MouseEvent) {
  if (e.detail !== 0) return // pointer clicks are handled by pointerdown/up
  if (recording.value) void finish()
  else {
    toggleMode = true
    void start()
  }
}
</script>

<template>
  <button
    v-if="supported"
    type="button"
    class="mic"
    :class="{ recording }"
    :disabled="transcribing"
    :aria-pressed="recording"
    :aria-label="recording ? 'Aufnahme beenden' : 'Spracheingabe (gedrückt halten oder klicken)'"
    :title="recording ? 'Aufnahme läuft – loslassen oder klicken zum Beenden' : 'Gedrückt halten zum Sprechen'"
    @pointerdown="onPointerDown"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
    @click="onClick"
    @contextmenu.prevent
  >
    <span v-if="transcribing" aria-hidden="true">…</span>
    <span v-else aria-hidden="true">🎤</span>
  </button>
</template>
