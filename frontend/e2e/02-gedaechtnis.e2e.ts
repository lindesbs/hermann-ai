import { acceptDialogs, card, chat, E2E, expect, lastAnswer, test } from './helpers'

test('2.1 Gedächtnis aus dem Chat: merken, nachschlagen, Link zur Erinnerung', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  await chat(page, 'Merk dir bitte: Mein E2E-Testhund heißt Bello und ist ein Dackel.')
  const note = page.locator('.memory-note').last()
  await expect(note).toContainText(/Gemerkt|Aktualisiert/)

  // Der Hinweis gibt es nur direkt nach der Antwort, nicht nach dem Neuladen des Gesprächs
  await note.getByRole('link').click()
  await expect(page).toHaveURL(/\/gedaechtnis\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('region', { name: 'Ausgewählte Erinnerung' })).toContainText('Bello')

  await page.goto('/')
  await chat(page, 'Wie heißt mein E2E-Testhund?')
  await expect(lastAnswer(page)).toContainText('Bello')
})

test('2.2 Gedächtnis-Ansicht: anlegen, Pflichtfelder, bearbeiten, Filter, Suche, Export, löschen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/gedaechtnis')
  await page.getByRole('button', { name: '+ Neue Erinnerung' }).click()
  const dialog = page.getByRole('dialog', { name: 'Neue Erinnerung' })
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('.field-error')).toHaveCount(3)

  await page.locator('#mem-category').selectOption('Vorliebe')
  await page.locator('#mem-title').fill(`${E2E}Lieblingsfarbe`)
  await page.locator('#mem-content').fill('Meine Lieblingsfarbe ist Petrol.')
  await page.locator('#mem-tags').fill('e2etag, farbe')
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog).toBeHidden()
  const mem = card(page, `${E2E}Lieblingsfarbe`)
  await expect(mem).toContainText('Petrol')
  await expect(mem).toContainText('manuell')

  await mem.getByRole('button', { name: 'Bearbeiten' }).click()
  await page.locator('#mem-content').fill('Meine Lieblingsfarbe ist Ochsenblut.')
  await page.getByRole('dialog', { name: 'Erinnerung bearbeiten' }).getByRole('button', { name: 'Speichern' }).click()
  await expect(mem).toContainText('Ochsenblut')

  await mem.getByRole('button', { name: '#e2etag' }).click()
  await expect(page.getByText('Tag: #e2etag')).toBeVisible()
  await expect(page.locator('article.memory-card')).toHaveCount(1)
  await page.getByRole('button', { name: 'Tag-Filter e2etag entfernen' }).click()

  await page.getByRole('group', { name: 'Nach Kategorie filtern' }).getByRole('button', { name: /^Vorliebe/ }).click()
  await expect(mem).toBeVisible()
  await page.getByRole('group', { name: 'Nach Kategorie filtern' }).getByRole('button', { name: /^Alle/ }).click()

  await page.locator('#mem-search').fill('Welche Farbe mag ich?')
  await expect(page.getByRole('heading', { name: /Treffer für/ })).toBeVisible()
  await expect(mem).toBeVisible()
  await page.locator('#mem-search').fill('')

  for (const [button, ext] of [['Export Markdown', '.md'], ['Export JSON', '.json']]) {
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: button }).click()
    expect((await download).suggestedFilename()).toMatch(new RegExp(`\\${ext}$`))
  }

  await mem.getByRole('button', { name: 'Löschen' }).click()
  await expect(mem).toHaveCount(0)
})
