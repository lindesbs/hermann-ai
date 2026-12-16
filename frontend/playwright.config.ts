import { defineConfig } from '@playwright/test'

// Browser-Abnahme gegen das laufende Entwicklungssystem (./dev.sh) mit echtem Ollama,
// Testcontainern (podman compose --profile test up -d) und Sprachdienst. Ablauf: docs/alpha-checkliste.md
export default defineConfig({
  testDir: 'e2e',
  testMatch: '*.e2e.ts',
  workers: 1, // gemeinsame DB und eine GPU
  timeout: 300_000,
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'e2e-report' }]],
  outputDir: 'e2e-results',
  globalSetup: './e2e/setup.ts',
  globalTeardown: './e2e/teardown.ts',
  use: {
    baseURL: 'http://127.0.0.1:5173',
    locale: 'de-DE',
    timezoneId: 'Europe/Berlin',
    permissions: ['microphone'],
    screenshot: 'on',
    trace: 'retain-on-failure',
    launchOptions: {
      args: [
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=/tmp/hermann-e2e/diktat.wav',
        '--autoplay-policy=no-user-gesture-required',
      ],
    },
  },
})
