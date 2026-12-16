import { expect, LLM, test, waitIdle } from './helpers'

// Chromium spielt als Mikrofon /tmp/hermann-e2e/diktat.wav ab („Wie spät ist es in Tokio?“, siehe setup.ts)

test('10.1 Einstellungen Sprache: Stimmen und Nachbearbeitung', async ({ page }) => {
  await page.goto('/einstellungen')
  await expect(page.locator('#voice-select option')).not.toHaveCount(1)
  await page.locator('#voice-select').selectOption('de_DE-kerstin-low')
  await page.locator('#speech-mode-select').selectOption('clean')
  await page.reload()
  await expect(page.locator('#voice-select')).toHaveValue('de_DE-kerstin-low')
  await page.locator('#voice-select').selectOption('')
})

test('10.2 Spracheingabe per Klick, Antwort wird vorgelesen', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('hermann.tts', 'true'))
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  const mic = page.getByRole('button', { name: 'Spracheingabe (gedrückt halten oder klicken)' })
  await mic.click()
  await expect(page.getByRole('button', { name: 'Aufnahme beenden' })).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: 'Aufnahme läuft' })).toBeVisible()
  await page.waitForTimeout(4_000)
  await page.getByRole('button', { name: 'Aufnahme beenden' }).click()

  await expect(page.locator('article.msg.user').last()).toContainText(/Tokio|Tokyo/i, { timeout: 60_000 })
  await waitIdle(page)
  const stopTts = page.getByRole('button', { name: '■ Vorlesen stoppen' })
  await expect(stopTts).toBeVisible({ timeout: LLM })
  await stopTts.click()
  await expect(stopTts).toBeHidden()
})

test('10.3 Spracheingabe ohne Vorlesen', async ({ page }) => {
  await page.goto('/')
  const mic = page.getByRole('button', { name: 'Spracheingabe (gedrückt halten oder klicken)' })
  await mic.click()
  await page.waitForTimeout(4_000)
  await page.getByRole('button', { name: 'Aufnahme beenden' }).click()
  await expect(page.locator('article.msg.user').last()).toContainText(/Tokio|Tokyo/i, { timeout: 60_000 })
  await waitIdle(page)
  await expect(page.getByRole('button', { name: '■ Vorlesen stoppen' })).toBeHidden()
})
