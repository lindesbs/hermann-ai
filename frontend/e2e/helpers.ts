import { expect, test as base, type Page } from '@playwright/test'

/** Präfix aller Testdaten; teardown.ts entfernt nur diese. */
export const E2E = 'E2E '
export const LLM = 180_000 // eine Modellantwort (gemma4:e4b) inkl. Werkzeugaufrufe

/** Seite mit gespeichertem Token (Abschnitt 0 testet den Dialog selbst). */
export const test = base.extend<{ page: Page }>({
  page: async ({ page }, use) => {
    await page.addInitScript((t) => {
      localStorage.setItem('hermann.token', t)
      localStorage.setItem('hermann.tts', 'false') // Vorlesen nur in 10.x
    }, process.env.HERMANN_E2E_TOKEN!)
    await use(page)
  },
})
export { expect }

/** Nachricht senden und warten, bis Hermann fertig ist (Stopp-Knopf weg). */
export async function chat(page: Page, text: string) {
  await page.locator('#chat-input').fill(text)
  await page.getByRole('button', { name: 'Senden' }).click()
  await expect(page.getByRole('button', { name: '■ Stopp' })).toBeVisible()
  await waitIdle(page)
}

export async function waitIdle(page: Page) {
  await expect(page.getByRole('button', { name: '■ Stopp' })).toBeHidden({ timeout: LLM })
  await expect(page.locator('.chat [role=alert]')).toHaveCount(0)
}

export const lastAnswer = (page: Page) => page.locator('article.msg.assistant').last()

/** Bestätigungsdialoge (confirm) automatisch annehmen. */
export const acceptDialogs = (page: Page) => page.on('dialog', (d) => d.accept())

export const card = (page: Page, title: string) => page.locator('article.memory-card', { has: page.getByRole('heading', { name: title }) })
