import type { Page } from '@playwright/test'
import { chat, expect, test } from './helpers'

// braucht die Nextcloud-Verbindung e2e-nc aus 03-verbindungen
// Das kleine Modell fragt trotz Anweisung manchmal erst nach, statt das Werkzeug aufzurufen
async function requestTask(page: Page, title: string) {
  await chat(page, `Lege in Nextcloud eine Aufgabe mit dem Titel "${title}" an. Ohne Fälligkeit und ohne Rückfrage.`)
  const card = page.getByRole('group', { name: /^Freigabe:/ }).last()
  if (!(await card.isVisible())) await chat(page, 'Ja, bitte anlegen.')
  return card
}

test('6.1 Freigabe im Chat: Aufgabe anlegen freigeben', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  const card = await requestTask(page, 'E2E Milch kaufen')
  await expect(card).toContainText('Wartet auf Freigabe')
  await expect(card).toContainText('E2E Milch kaufen')

  await page.getByRole('button', { name: /^Offene Freigaben:/ }).click()
  await expect(page.locator('#pending-list')).toContainText('E2E Milch kaufen')
  await page.getByRole('button', { name: /^Offene Freigaben:/ }).click()

  await card.getByRole('button', { name: 'Freigeben' }).click()
  await expect(card).toContainText('Ausgeführt', { timeout: 60_000 })
  await expect(card.locator('pre.tool-result')).toBeVisible()
  await expect(card.getByRole('button', { name: 'Freigeben' })).toHaveCount(0)
})

test('6.2 Freigabe im Chat: ablehnen, Zustand bleibt nach Neuladen', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  const card = await requestTask(page, 'E2E Nicht anlegen')
  await expect(card).toContainText('Wartet auf Freigabe')
  await card.getByRole('button', { name: 'Ablehnen' }).click()
  await expect(card).toContainText('Abgelehnt', { timeout: 60_000 })
  await page.reload()
  await page.getByRole('button', { name: /^Offene Freigaben:/ }).click()
  await expect(page.locator('#pending-list')).not.toContainText('E2E')
})
