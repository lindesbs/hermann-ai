import { ref, watch } from 'vue'
import { api, type SpeechMode, type Voice } from '../services/api'
import { stripMarkdown } from '../services/markdown'

const TTS_KEY = 'hermann.tts'
const VOICE_KEY = 'hermann.voice'
const MODE_KEY = 'hermann.speechMode'
const MODES: SpeechMode[] = ['clean', 'raw', 'structured', 'email']
const MIME = 'audio/webm;codecs=opus'

// Module-level state: one microphone and one speaker for the whole app.
const recording = ref(false)
const transcribing = ref(false)
const speaking = ref(false)
const error = ref('')
const ttsEnabled = ref(localStorage.getItem(TTS_KEY) !== 'false')
const voice = ref(localStorage.getItem(VOICE_KEY) ?? '')
const voices = ref<Voice[]>([])
const storedMode = localStorage.getItem(MODE_KEY) as SpeechMode | null
const speechMode = ref<SpeechMode>(storedMode && MODES.includes(storedMode) ? storedMode : 'clean')
const lastRaw = ref('') // raw transcript of the last dictation, only if the cleanup changed it
const supported = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'

watch(ttsEnabled, (v) => localStorage.setItem(TTS_KEY, String(v)))
watch(voice, (v) => (v ? localStorage.setItem(VOICE_KEY, v) : localStorage.removeItem(VOICE_KEY)))
watch(speechMode, (v) => localStorage.setItem(MODE_KEY, v))

let recorder: MediaRecorder | null = null
let chunks: Blob[] = []
let starting: Promise<void> | null = null
let stopped: Promise<void> | null = null

let audio: HTMLAudioElement | null = null
let audioUrl = ''
let synthAbort: AbortController | null = null

function micError(e: unknown): string {
  const name = e instanceof DOMException ? e.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError')
    return 'Mikrofonzugriff verweigert. Bitte im Browser für diese Seite erlauben.'
  if (name === 'NotFoundError') return 'Kein Mikrofon gefunden.'
  return `Mikrofon nicht verfügbar: ${e instanceof Error ? e.message : String(e)}`
}

async function start(): Promise<void> {
  stopPlayback()
  if (recording.value || starting || transcribing.value) return
  error.value = ''
  lastRaw.value = ''
  if (!supported) {
    error.value = 'Spracheingabe wird von diesem Browser nicht unterstützt.'
    return
  }
  starting = (async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream, MediaRecorder.isTypeSupported(MIME) ? { mimeType: MIME } : undefined)
      chunks = []
      rec.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data)
      stopped = new Promise((resolve) => {
        rec.onstop = () => {
          stream.getTracks().forEach((t) => t.stop())
          resolve()
        }
      })
      rec.start()
      recorder = rec
      recording.value = true
    } catch (e) {
      error.value = micError(e)
    }
  })()
  await starting
  starting = null
}

/** Stop recording and return the transcribed text ('' if nothing recognized or failed). */
async function stop(): Promise<string> {
  if (starting) await starting // pointerup can arrive before getUserMedia resolved
  const rec = recorder
  if (!rec) return ''
  recorder = null
  if (rec.state !== 'inactive') rec.stop()
  await stopped
  recording.value = false
  const blob = new Blob(chunks, { type: rec.mimeType || 'audio/webm' })
  chunks = []
  if (blob.size === 0) return ''
  transcribing.value = true
  try {
    const { text, raw, warning } = await api.transcribe(blob, speechMode.value)
    if (!text.trim()) error.value = 'Nichts verstanden – bitte noch einmal.'
    else if (warning) error.value = warning
    lastRaw.value = raw && raw.trim() !== text.trim() ? raw.trim() : ''
    return text.trim()
  } catch (e) {
    error.value = `Transkription fehlgeschlagen: ${e instanceof Error ? e.message : String(e)}`
    return ''
  } finally {
    transcribing.value = false
  }
}

function stopPlayback(): void {
  synthAbort?.abort()
  synthAbort = null
  if (audio) {
    audio.pause()
    audio.src = ''
    audio = null
  }
  if (audioUrl) URL.revokeObjectURL(audioUrl)
  audioUrl = ''
  speaking.value = false
}

/** Read text aloud via /speech/synthesize (markdown stripped). */
async function speak(text: string): Promise<void> {
  stopPlayback()
  const plain = stripMarkdown(text)
  if (!plain) return
  const ctrl = new AbortController()
  synthAbort = ctrl
  speaking.value = true
  try {
    const blob = await api.synthesize(plain, voice.value || undefined, ctrl.signal)
    if (ctrl.signal.aborted) return
    audioUrl = URL.createObjectURL(blob)
    audio = new Audio(audioUrl)
    audio.onended = stopPlayback
    await audio.play()
  } catch (e) {
    if (!ctrl.signal.aborted) {
      error.value = `Vorlesen fehlgeschlagen: ${e instanceof Error ? e.message : String(e)}`
      stopPlayback()
    }
  }
}

async function loadVoices(): Promise<void> {
  try {
    voices.value = await api.voices()
  } catch {
    voices.value = [] // speech service optional; the select just stays empty
  }
}

export function useVoice() {
  return {
    supported,
    recording,
    transcribing,
    speaking,
    error,
    ttsEnabled,
    voice,
    voices,
    speechMode,
    lastRaw,
    start,
    stop,
    speak,
    stopPlayback,
    loadVoices,
  }
}
