import { expect, test } from '@playwright/test'

test('0.1 Token-Dialog, falsches und richtiges Token, Abmelden', async ({ page }) => {
  await page.goto('/')
  const dialog = page.getByRole('dialog', { name: 'Zugriffstoken' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('Hermann benötigt ein API-Token.')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible() // ohne Token kein Wegklicken

  await page.locator('#token-input').fill('falsch')
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toContainText('Das gespeicherte Token wurde vom Server abgelehnt.')

  await page.locator('#token-input').fill(process.env.HERMANN_E2E_TOKEN!)
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('Wie kann ich helfen?')).toBeVisible()

  await page.reload()
  await expect(dialog).toBeHidden() // Token bleibt im Browser gespeichert

  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Abmelden' }).click()
  await expect(dialog).toBeVisible()
})
