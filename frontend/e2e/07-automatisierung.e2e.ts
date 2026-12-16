import { NC, ncAuth } from './env'
import { acceptDialogs, card, E2E, expect, test } from './helpers'

const WF = `${E2E}Kalender`

test('7.1 Automatisierung: Workflow anlegen mit Zeitplan-Vorschau und Fehlerprüfung', async ({ page }) => {
  await page.goto('/automatisierung')
  await page.getByRole('button', { name: '+ Workflow anlegen' }).click()
  const dialog = page.getByRole('dialog', { name: 'Workflow anlegen' })
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('#wf-kind-hint')).toHaveClass(/field-error/)

  await page.locator('#wf-kind').selectOption({ label: 'Tägliche Kalenderübersicht' })
  await expect(page.locator('#wf-schedule')).toHaveValue('0 7 * * *')
  await expect(page.locator('#wf-schedule-hint')).toHaveText('täglich 07:00')
  await page.locator('#wf-schedule').fill('30 6 * * 1-5')
  await expect(page.locator('#wf-schedule-hint')).toContainText('06:30')
  await page.locator('#wf-schedule').fill('kein cron')
  await page.locator('#wf-name').fill(WF)
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(page.locator('#wf-schedule-hint')).toHaveClass(/field-error/)
  await page.locator('#wf-schedule').fill('0 7 * * *')
  await dialog.getByLabel('Sofort aktivieren').check()
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()

  const wf = card(page, WF)
  await expect(wf).toContainText('täglich 07:00')
  await expect(wf).toContainText('Letzter Lauf: noch nie')
  await expect(wf.locator('time').first()).toBeVisible() // nächster Lauf
})

// Ohne Termine/Aufgaben meldet die Kalenderübersicht nichts – daher ein Termin heute im Testkalender
const EVENT_URL = `${NC.url}/remote.php/dav/calendars/${NC.user}/personal/e2e-agenda.ics`

test('7.2 Automatisierung: jetzt ausführen, Verlauf, Glocke', async ({ page, request }) => {
  const d = new Date().toISOString().slice(0, 10).replaceAll('-', '')
  const ics = `BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//e2e//DE\r\nBEGIN:VEVENT\r\nUID:e2e-agenda\r\nDTSTAMP:${d}T000000Z\r\nDTSTART;VALUE=DATE:${d}\r\nSUMMARY:E2E Zahnarzt\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n`
  const put = await request.put(EVENT_URL, { headers: { ...ncAuth, 'Content-Type': 'text/calendar' }, data: ics })
  expect(put.ok()).toBeTruthy()

  await page.goto('/automatisierung')
  const wf = card(page, WF)
  await wf.getByRole('button', { name: 'Jetzt ausführen' }).click()
  await expect(wf.getByRole('status')).toHaveText('Erfolgreich', { timeout: 120_000 })
  await wf.getByRole('button', { name: 'Verlauf anzeigen' }).click()
  await expect(wf.locator('.doc-list li').first()).toContainText('manuell')

  const bell = page.getByRole('button', { name: /^Benachrichtigungen:/ })
  await expect(bell).not.toHaveAccessibleName('Benachrichtigungen: 0 ungelesen', { timeout: 60_000 })
  await bell.click()
  await expect(page.locator('#notification-list li.notification', { hasText: 'E2E Zahnarzt' })).toBeVisible()
  await request.delete(EVENT_URL, { headers: ncAuth })
})

test('7.3 Automatisierung: bearbeiten, deaktivieren, entfernen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/automatisierung')
  const wf = card(page, WF)
  await wf.getByRole('button', { name: 'Bearbeiten' }).click()
  await page.locator('#wf-schedule').fill('0 8 * * 1')
  await page.getByRole('dialog', { name: 'Workflow bearbeiten' }).getByRole('button', { name: 'Speichern' }).click()
  await expect(wf).toContainText('08:00')

  // Die Karte zeigt den Haken erst nach Bestätigung durch den Server, daher click() statt uncheck()
  await wf.getByRole('checkbox').click()
  await expect(wf.getByRole('checkbox')).not.toBeChecked()
  await expect(wf).toContainText('Inaktiv')
  await expect(wf).toContainText('(inaktiv)')
  await page.reload()
  await expect(card(page, WF)).toContainText('Inaktiv')

  await card(page, WF).getByRole('button', { name: 'Entfernen' }).click()
  await expect(card(page, WF)).toHaveCount(0)
})
