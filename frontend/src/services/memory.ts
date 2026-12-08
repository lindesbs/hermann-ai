import { MEMORY_CATEGORIES, type CategoryCount, type Memory, type MemoryInput } from './api'

export interface MemoryGroup {
  category: string
  items: Memory[]
}

/**
 * Group memories by category in the fixed display order. Every known category is
 * returned (possibly empty); unknown categories (the list is "erweiterbar") follow alphabetically.
 * Inside a group the input order is kept (server: newest first, or by relevance with `q`).
 */
export function groupByCategory(memories: Memory[]): MemoryGroup[] {
  const map = new Map<string, Memory[]>(MEMORY_CATEGORIES.map((c) => [c, []]))
  const extra: string[] = []
  for (const m of memories) {
    if (!map.has(m.category)) {
      map.set(m.category, [])
      extra.push(m.category)
    }
    map.get(m.category)!.push(m)
  }
  const order = [...MEMORY_CATEGORIES, ...extra.sort((a, b) => a.localeCompare(b, 'de'))]
  return order.map((category) => ({ category, items: map.get(category)! }))
}

/** Category counts in display order; missing categories count 0. */
export function orderedCounts(counts: CategoryCount[]): CategoryCount[] {
  const byId = new Map(counts.map((c) => [c.id as string, c.count]))
  const known = MEMORY_CATEGORIES.map((id) => ({ id, count: byId.get(id) ?? 0 }))
  const extra = counts.filter((c) => !(MEMORY_CATEGORIES as readonly string[]).includes(c.id))
  return [...known, ...extra]
}

/** "a, b ,,A" → ["a", "b"] (trimmed, empty dropped, case-insensitive duplicates removed). */
export function parseTags(input: string): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const raw of input.split(',')) {
    const t = raw.trim()
    if (t && !seen.has(t.toLowerCase())) {
      seen.add(t.toLowerCase())
      out.push(t)
    }
  }
  return out
}

/** German validation messages per field; empty object = valid. */
export function validateMemory(m: { category: string; title: string; content: string }): Partial<
  Record<keyof MemoryInput, string>
> {
  const errors: Partial<Record<keyof MemoryInput, string>> = {}
  if (!(MEMORY_CATEGORIES as readonly string[]).includes(m.category)) errors.category = 'Bitte eine Kategorie wählen.'
  if (!m.title.trim()) errors.title = 'Bitte einen Titel eingeben.'
  if (!m.content.trim()) errors.content = 'Bitte einen Inhalt eingeben.'
  return errors
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })
}
