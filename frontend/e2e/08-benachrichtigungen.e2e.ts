import { readFileSync } from 'node:fs'
import { DIR, SMTP_PORT } from './env'
import { expect, test } from './helpers'

test('8.1 Glocke: alle gelesen, einzeln löschen', async ({ page }) => {
  await page.goto('/')
  const bell = page.getByRole('button', { name: /^Benachrichtigungen:/ })
  await bell.click()
  const list = page.locator('#notification-list')
  const items = list.locator('li.notification')
  await expect(items.first()).toBeVisible() // mindestens die aus 7.2
  const before = await items.count()
  const readAll = list.getByRole('button', { name: 'Alle gelesen' })
  if (await readAll.isEnabled()) await readAll.click()
  await expect(bell).toHaveAccessibleName('Benachrichtigungen: 0 ungelesen')
  await expect(list.locator('li.notification.unread')).toHaveCount(0)
  await items.first().getByRole('button', { name: 'Löschen' }).click()
  await expect(items).toHaveCount(before - 1)
})

const channel = (page: import('@playwright/test').Page, name: string) =>
  page.locator('fieldset', { has: page.locator('legend', { hasText: new RegExp(`^${name}$`) }) })

test('8.2 Kanal E-Mail: speichern und Testnachricht', async ({ page }) => {
  await page.goto('/einstellungen')
  const mail = channel(page, 'E-Mail')
  await mail.getByLabel('Aktiv').check()
  await page.locator('#smtp-host').fill('127.0.0.1')
  await page.locator('#smtp-port').fill(String(SMTP_PORT))
  await page.locator('#smtp-security').selectOption('none')
  await page.locator('#smtp-from').fill('hermann@e2e.test')
  await page.locator('#smtp-to').fill('stefan@e2e.test')
  await mail.getByRole('button', { name: 'Speichern' }).click()
  await expect(mail.getByRole('status')).toHaveText('Gespeichert.')
  await mail.getByRole('button', { name: 'Testnachricht senden' }).click()
  await expect(mail.getByRole('status')).toHaveText('Testnachricht gesendet.', { timeout: 30_000 })
  await expect.poll(() => readFileSync(`${DIR}/smtp.log`, 'utf8')).toContain('stefan@e2e.test')
})

test('8.3 Kanal Nextcloud: Benachrichtigung an das eigene Konto', async ({ page }) => {
  await page.goto('/einstellungen')
  const nc = channel(page, 'Nextcloud')
  await nc.getByLabel('Aktiv').check()
  await page.locator('#nc-connection').selectOption('e2e-nc')
  await page.locator('#nc-method').selectOption('notification')
  await page.locator('#nc-target').fill('')
  await nc.getByRole('button', { name: 'Speichern' }).click()
  await expect(nc.getByRole('status')).toHaveText('Gespeichert.')
  await nc.getByRole('button', { name: 'Testnachricht senden' }).click()
  await expect(nc.getByRole('status')).toHaveText('Testnachricht gesendet.', { timeout: 30_000 })
})

test('8.4 Kanäle deaktivieren', async ({ page }) => {
  await page.goto('/einstellungen')
  for (const name of ['E-Mail', 'Nextcloud']) {
    const ch = channel(page, name)
    await ch.getByLabel('Aktiv').uncheck()
    await ch.getByRole('button', { name: 'Speichern' }).click()
    await expect(ch.getByRole('status')).toHaveText('Gespeichert.')
  }
})
