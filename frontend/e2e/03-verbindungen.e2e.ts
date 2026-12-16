import { FJ, NC } from './env'
import { acceptDialogs, card, expect, test } from './helpers'

test('3.1 Verbindungen: Nextcloud mit falschem, dann richtigem App-Passwort; prüfen', async ({ page }) => {
  await page.goto('/einstellungen')
  await page.getByRole('button', { name: '+ Verbindung hinzufügen' }).click()
  await page.locator('#conn-type').selectOption('nextcloud')
  await page.locator('#conn-name').fill('e2e-nc')
  await page.locator('#conn-url').fill(NC.url)
  await page.locator('#conn-user').fill(NC.user)
  await page.locator('#conn-secret').fill('falsches-passwort')
  await page.getByRole('dialog', { name: 'Verbindung hinzufügen' }).getByRole('button', { name: 'Speichern' }).click()
  // eine fehlgeschlagene Prüfung speichert trotzdem; die Karte zeigt den Fehler
  const nc = card(page, 'e2e-nc')
  await expect(nc.getByRole('status')).toHaveText('Fehler', { timeout: 30_000 })
  await expect(nc.getByRole('alert')).toContainText('Prüfung fehlgeschlagen')

  await nc.getByRole('button', { name: 'Bearbeiten' }).click()
  await page.locator('#conn-secret').fill(NC.password)
  await page.getByRole('dialog', { name: 'Verbindung bearbeiten' }).getByRole('button', { name: 'Speichern' }).click()
  await expect(nc.getByRole('status')).toHaveText('Verbunden', { timeout: 30_000 })
  await expect(nc.getByRole('alert')).toHaveCount(0)

  await nc.getByRole('button', { name: 'Prüfen' }).click()
  await expect(nc.getByRole('status')).toHaveText('Verbunden', { timeout: 30_000 })
  await expect(nc).not.toContainText('Zuletzt geprüft: noch nie')
})

test('3.2 Verbindungen: Forgejo mit Token, Benutzer wird ermittelt', async ({ page }) => {
  await page.goto('/einstellungen')
  await page.getByRole('button', { name: '+ Verbindung hinzufügen' }).click()
  await page.locator('#conn-type').selectOption('forgejo')
  await page.locator('#conn-name').fill('e2e-fj')
  await page.locator('#conn-url').fill(FJ.url)
  await page.locator('#conn-secret').fill(FJ.token)
  await page.getByRole('dialog', { name: 'Verbindung hinzufügen' }).getByRole('button', { name: 'Speichern' }).click()
  const fj = card(page, 'e2e-fj')
  await expect(fj.getByRole('status')).toHaveText('Verbunden', { timeout: 30_000 })
  await expect(fj).toContainText(`Benutzer: ${FJ.user}`)
})

test('3.3 Verbindungen: Pflichtfelder, Name doppelt, Entfernen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/einstellungen')
  await page.getByRole('button', { name: '+ Verbindung hinzufügen' }).click()
  const dialog = page.getByRole('dialog', { name: 'Verbindung hinzufügen' })
  await page.locator('#conn-type').selectOption('nextcloud')
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('.field-error')).not.toHaveCount(0)

  await page.locator('#conn-name').fill('e2e-nc')
  await page.locator('#conn-url').fill('http://127.0.0.1:9')
  await page.locator('#conn-user').fill('x')
  await page.locator('#conn-secret').fill('x')
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.getByRole('alert')).toContainText('existiert bereits')

  await page.locator('#conn-name').fill('e2e-weg')
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  const weg = card(page, 'e2e-weg')
  await expect(weg.getByRole('status')).toHaveText('Fehler', { timeout: 30_000 })
  await weg.getByRole('button', { name: 'Entfernen' }).click()
  await expect(weg).toHaveCount(0)
})
