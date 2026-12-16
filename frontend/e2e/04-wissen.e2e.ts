import { DIR, NC } from './env'
import { acceptDialogs, card, chat, E2E, expect, lastAnswer, test } from './helpers'

const LOCAL = `${E2E}Hausakten`
const CLOUD = `${E2E}Nextcloud-Garten`

test('4.1 Wissen: lokalen Ordner hinzufügen, indexieren, Dokumente ansehen', async ({ page }) => {
  await page.goto('/wissen')
  await page.getByRole('button', { name: '+ Quelle hinzufügen' }).click()
  const dialog = page.getByRole('dialog', { name: 'Quelle hinzufügen' })
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('.field-error')).not.toHaveCount(0)
  await page.locator('#src-name').fill(LOCAL)
  await page.locator('#src-path').fill(`${DIR}/wissen`)
  await dialog.getByRole('button', { name: 'Speichern' }).click()

  const src = card(page, LOCAL)
  await expect(src.getByRole('status').first()).toHaveText('Bereit', { timeout: 120_000 })
  await expect(src).toContainText('1 Dokumente')
  await src.getByRole('button', { name: '▸ Dokumente' }).click()
  await expect(src.getByRole('button', { name: /Heizung im Keller|heizung\.md/ })).toBeVisible()

  const popup = page.waitForEvent('popup')
  await src.getByRole('button', { name: /Heizung im Keller|heizung\.md/ }).click()
  await (await popup).waitForLoadState()
})

test('4.2 Wissen: Suche findet den Inhalt und öffnet das Dokument', async ({ page }) => {
  await page.goto('/wissen')
  await page.locator('#kn-search').fill('Wartungscode Heizung')
  await page.getByRole('button', { name: 'Suchen' }).click()
  const hit = page.locator('li.hit').first()
  await expect(hit).toContainText('4711-KX')
  const popup = page.waitForEvent('popup')
  await hit.getByRole('button').first().click()
  await (await popup).waitForLoadState()
  await page.getByRole('button', { name: 'Suchergebnisse schließen' }).click()
})

test('4.3 Wissen im Chat: Antwort mit Quellenangabe', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  await chat(page, 'Wie lautet laut meinen Dokumenten der Wartungscode der Heizung im Keller?')
  await expect(lastAnswer(page)).toContainText('4711')
  const sources = lastAnswer(page).getByRole('region', { name: 'Quellen' })
  await expect(sources).toBeVisible()
  const popup = page.waitForEvent('popup')
  await sources.getByRole('button').first().click()
  await (await popup).waitForLoadState()
})

test('4.4 Wissen: Nextcloud-Ordner als Quelle', async ({ page, request }) => {
  const dav = `${NC.url}/remote.php/dav/files/${NC.user}`
  const auth = { Authorization: `Basic ${Buffer.from(`${NC.user}:${NC.password}`).toString('base64')}` }
  await request.fetch(`${dav}/E2E-Wissen`, { method: 'MKCOL', headers: auth })
  const put = await request.put(`${dav}/E2E-Wissen/garten.md`, {
    headers: auth,
    data: '# Garten\n\nDie Tomaten im E2E-Garten heißen Ochsenherz.\n',
  })
  expect(put.ok()).toBeTruthy()

  await page.goto('/wissen')
  await page.getByRole('button', { name: '+ Quelle hinzufügen' }).click()
  await page.locator('#src-name').fill(CLOUD)
  await page.getByLabel('Nextcloud (WebDAV)').check()
  await page.locator('#src-conn').fill('e2e-nc')
  await page.locator('#src-path').fill('/E2E-Wissen')
  await page.getByRole('dialog', { name: 'Quelle hinzufügen' }).getByRole('button', { name: 'Speichern' }).click()
  const src = card(page, CLOUD)
  await expect(src.getByRole('status').first()).toHaveText('Bereit', { timeout: 120_000 })
  await expect(src).toContainText('1 Dokumente')

  await page.locator('#kn-search').fill('Tomatensorte im Garten')
  await page.getByRole('button', { name: 'Suchen' }).click()
  await expect(page.locator('li.hit').first()).toContainText('Ochsenherz')
})

test('4.5 Wissen: bearbeiten, deaktivieren, neu indexieren, vollständig neu aufbauen, entfernen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/wissen')
  const src = card(page, LOCAL)
  await src.getByRole('button', { name: 'Bearbeiten' }).click()
  const dialog = page.getByRole('dialog', { name: 'Quelle bearbeiten' })
  await page.locator('#src-include').fill('**/*.md')
  await dialog.getByLabel('Aktiv').uncheck()
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(src).toContainText('deaktiviert')
  await src.getByRole('button', { name: 'Bearbeiten' }).click()
  await dialog.getByLabel('Aktiv').check()
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(src).not.toContainText('deaktiviert')

  await src.getByRole('button', { name: 'Neu indexieren' }).click()
  await expect(src.getByRole('status').first()).toHaveText('Bereit', { timeout: 120_000 })
  await src.getByRole('button', { name: 'Vollständig neu aufbauen' }).click()
  await expect(src.getByRole('status').first()).toHaveText('Bereit', { timeout: 120_000 })
  await expect(src).toContainText('1 Dokumente')

  for (const name of [LOCAL, CLOUD]) {
    await card(page, name).getByRole('button', { name: 'Entfernen' }).click()
    await expect(card(page, name)).toHaveCount(0)
  }
})
