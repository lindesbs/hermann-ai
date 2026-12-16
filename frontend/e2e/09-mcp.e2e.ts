import { BACKEND } from './env'
import { acceptDialogs, card, chat, expect, lastAnswer, test } from './helpers'

const NAME = 'e2e-obst'

test('9.1 MCP-Server (stdio) hinzufügen, Werkzeuge werden gelistet', async ({ page }) => {
  await page.goto('/einstellungen')
  await page.getByRole('button', { name: '+ MCP-Server hinzufügen' }).click()
  const dialog = page.getByRole('dialog', { name: 'MCP-Server hinzufügen' })
  await dialog.getByRole('button', { name: 'Speichern' }).click()
  await expect(dialog.locator('.field-error')).not.toHaveCount(0)
  await page.locator('#mcp-transport').selectOption('stdio')
  await page.locator('#mcp-name').fill(NAME)
  await page.locator('#mcp-command').fill(`${BACKEND}/.venv/bin/python`)
  await page.locator('#mcp-args').fill(`${BACKEND}/tests/mcp_test_server.py`)
  await page.locator('#mcp-env').fill('TEST_SECRET=kiwi42')
  await dialog.getByRole('button', { name: 'Speichern' }).click()

  const srv = card(page, NAME)
  await expect(srv.getByRole('status')).toHaveText('Verbunden', { timeout: 60_000 })
  await expect(srv).toContainText('4 Werkzeuge')
  await expect(srv).toContainText('Variablen: TEST_SECRET')
  await expect(srv).not.toContainText('kiwi42')
  await expect(srv.locator('code', { hasText: 'get_fruit' })).toBeVisible()
})

test('9.2 MCP-Werkzeug im Chat: erst mit Freigabe, nach Haken ohne', async ({ page }) => {
  acceptDialogs(page) // Rückfrage beim Anhaken
  await page.goto('/')
  await page.getByText('Schnell (fast)').click()
  const ask = 'Benutze das MCP-Werkzeug get_fruit und sag mir, welches Obst Stefan mag.'
  await chat(page, ask)
  const approval = page.getByRole('group', { name: /^Freigabe:/ }).last()
  await expect(approval).toContainText('get_fruit')
  await approval.getByRole('button', { name: 'Freigeben' }).click()
  await expect(approval.locator('pre.tool-result')).toContainText('Mangos', { timeout: 60_000 })

  await page.goto('/einstellungen')
  const box = card(page, NAME).getByRole('checkbox', { name: /get_fruit/ })
  await box.click() // Haken erscheint erst nach Bestätigung durch den Server
  await expect(box).toBeChecked()
  await page.reload()
  await expect(card(page, NAME).getByRole('checkbox', { name: /get_fruit/ })).toBeChecked()

  await page.goto('/')
  await chat(page, ask)
  await expect(lastAnswer(page)).toContainText('Mango')
  await expect(page.getByRole('group', { name: /^Freigabe:/ })).toHaveCount(0)
})

test('9.3 MCP-Server prüfen, bearbeiten, entfernen', async ({ page }) => {
  acceptDialogs(page)
  await page.goto('/einstellungen')
  const srv = card(page, NAME)
  await srv.getByRole('button', { name: 'Prüfen' }).click()
  await expect(srv.getByRole('status')).toHaveText('Verbunden', { timeout: 60_000 })
  await srv.getByRole('button', { name: 'Bearbeiten' }).click()
  await page.locator('#mcp-command').fill('/gibt/es/nicht')
  await page.getByRole('dialog', { name: 'MCP-Server bearbeiten' }).getByRole('button', { name: 'Speichern' }).click()
  await expect(srv.getByRole('status')).toHaveText('Fehler', { timeout: 60_000 })
  await expect(srv.getByRole('alert')).toBeVisible()
  await srv.getByRole('button', { name: 'Entfernen' }).click()
  await expect(srv).toHaveCount(0)
})
