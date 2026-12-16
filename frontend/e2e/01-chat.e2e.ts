import { acceptDialogs, chat, expect, lastAnswer, test, waitIdle } from './helpers'

test('1.1 Chat: Frage im Modus Schnell, Antwort wird gestreamt, Gespräch in der Liste', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  await chat(page, 'E2E: Antworte nur mit dem Wort Banane.')
  await expect(lastAnswer(page)).toContainText(/banane/i)
  await expect(page).toHaveURL(/\/c\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('navigation', { name: 'Gespräche' }).getByRole('button', { name: /E2E/ }).first()).toBeVisible()

  // 1.2 nach dem Neuladen ist der Verlauf noch da
  await page.reload()
  await expect(page.locator('article.msg.user')).toContainText('Antworte nur mit dem Wort Banane.')
  await expect(lastAnswer(page)).toContainText(/banane/i)
})

test('1.2 Chat: Modus Gründlich und Rückfrage im selben Gespräch', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Gründlich (think)').click()
  await chat(page, 'E2E: Merke dir für dieses Gespräch die Zahl 17. Antworte nur mit OK.')
  await chat(page, 'Welche Zahl habe ich dir eben genannt? Antworte nur mit der Zahl.')
  await expect(lastAnswer(page)).toContainText('17')
})

test('1.3 Chat: Stopp bricht eine lange Antwort ab', async ({ page }) => {
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  await page.locator('#chat-input').fill('E2E: Schreibe eine sehr lange Geschichte über einen Leuchtturm, mindestens 1500 Wörter.')
  await page.getByRole('button', { name: 'Senden' }).click()
  await expect(lastAnswer(page)).toContainText(/\w{4,}/, { timeout: 120_000 })
  await page.getByRole('button', { name: '■ Stopp' }).click()
  await expect(page.getByRole('button', { name: 'Senden' })).toBeVisible()
  await waitIdle(page)
})

test('1.4 Chat: neues Gespräch, wechseln, löschen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  await chat(page, 'E2E Löschtest: Antworte nur mit OK.')
  const list = page.getByRole('navigation', { name: 'Gespräche' })
  const entry = list.locator('li', { hasText: 'E2E Löschtest' })
  await expect(entry).toHaveCount(1)

  await page.getByRole('button', { name: '+ Neues Gespräch' }).click()
  await expect(page.getByText('Wie kann ich helfen?')).toBeVisible()
  await entry.getByRole('button').first().click()
  await expect(page.locator('article.msg.user')).toContainText('E2E Löschtest')

  await entry.getByRole('button', { name: /löschen/ }).click()
  await expect(entry).toHaveCount(0)
})
