import { resolve } from 'node:path'
import { acceptDialogs, card, chat, E2E, expect, lastAnswer, test } from './helpers'

const LOCAL = `${E2E}hermann-ai`
const REMOTE = `${E2E}Forgejo-Projekt`
const REPO_PATH = resolve(import.meta.dirname, '../..')

test('5.1 Projekte: lokales Git-Repository hinzufügen, synchronisieren, Detailansicht', async ({ page }) => {
  await page.goto('/projekte')
  await page.getByRole('button', { name: '+ Projekt hinzufügen' }).click()
  const dialog = page.getByRole('dialog', { name: 'Projekt hinzufügen' })
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('.field-error')).not.toHaveCount(0)
  await page.locator('#prj-name').fill(LOCAL)
  await page.locator('#prj-desc').fill('Persönlicher KI-Assistent')
  await page.locator('#prj-path').fill(REPO_PATH)
  await dialog.getByRole('button', { name: 'Speichern' }).click()

  const prj = card(page, LOCAL)
  await expect(prj.getByRole('status')).toHaveText('Bereit', { timeout: 180_000 })
  await expect(prj).not.toContainText('Letzter Commit: unbekannt')
  await prj.getByRole('link', { name: LOCAL }).click()

  await expect(page.getByRole('heading', { name: LOCAL, level: 2 })).toBeVisible()
  const git = page.getByRole('region', { name: 'Git' })
  await expect(git).toContainText('main')
  await expect(git.getByRole('table')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Stack' })).toContainText('Python')
  await expect(page.getByRole('region', { name: 'Abhängigkeiten' })).not.toContainText('Noch nicht geprüft')
  await expect(page.getByRole('region', { name: 'Remote' })).toContainText('Kein Remote verbunden.')

  await page.getByRole('button', { name: 'Jetzt synchronisieren' }).click()
  await expect(page.getByRole('status').first()).toHaveText('Bereit', { timeout: 180_000 })
  await expect(page.getByRole('region', { name: 'Verlauf' })).toBeVisible()
})

// Das Forgejo-Token der Testinstanz darf nur lesen: wir nehmen das vorhandene Test-Repo mit Issue „Fehler im Login“ und PR „WIP: Neues Feature“.
test('5.2 Projekte: Forgejo-Repository mit Issue', async ({ page }) => {
  await page.goto('/projekte')
  await page.getByRole('button', { name: '+ Projekt hinzufügen' }).click()
  await page.locator('#prj-name').fill(REMOTE)
  await page.locator('#prj-conn').selectOption('e2e-fj')
  await page.locator('#prj-repo-filter').fill('hermann-test')
  await page.locator('#prj-repo').selectOption({ index: 0 })
  await page.getByRole('dialog', { name: 'Projekt hinzufügen' }).getByRole('button', { name: 'Speichern' }).click()

  const prj = card(page, REMOTE)
  await expect(prj.getByRole('status')).toHaveText('Bereit', { timeout: 180_000 })
  await expect(prj).toContainText('1 offene Issues')
  await prj.getByRole('link', { name: REMOTE }).click()
  const remote = page.getByRole('region', { name: 'Remote' })
  await expect(remote.getByRole('link', { name: /Fehler im Login/ })).toBeVisible()
  await remote.getByRole('tab', { name: /Pull Requests/ }).click()
  await expect(remote).toContainText('WIP: Neues Feature')
})

test('5.3 Projekte: Filter, Sortierung, „Im Chat fragen“', async ({ page }) => {
  await page.goto('/projekte')
  const chips = page.getByRole('group', { name: 'Filter' }).getByRole('button')
  for (const chip of await chips.all()) await chip.click()
  await chips.first().click()
  await page.getByLabel('Sortierung').selectOption({ index: 1 })
  await expect(card(page, LOCAL)).toBeVisible()

  await card(page, LOCAL).getByRole('link', { name: LOCAL }).click()
  await page.getByRole('button', { name: 'Im Chat fragen' }).click()
  await expect(page).toHaveURL('/') // Frage steht im Eingabefeld, wird aber nicht automatisch gesendet
  const question = await page.locator('#chat-input').inputValue()
  expect(question).toContain(LOCAL)
  await page.getByText('Schnell (fast)').click()
  await chat(page, question)
  await expect(lastAnswer(page)).toContainText(/commit|branch|python/i)
})

test('5.4 Projekte: bearbeiten und entfernen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/projekte')
  await card(page, REMOTE).getByRole('button', { name: 'Bearbeiten' }).click()
  await page.locator('#prj-desc').fill('Testprojekt auf Forgejo')
  await page.getByRole('dialog', { name: 'Projekt bearbeiten' }).getByRole('button', { name: 'Speichern' }).click()
  await expect(card(page, REMOTE)).toContainText('Testprojekt auf Forgejo')
  for (const name of [LOCAL, REMOTE]) {
    await card(page, name).getByRole('button', { name: 'Entfernen' }).click()
    await expect(card(page, name)).toHaveCount(0)
  }
})
