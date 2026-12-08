import MarkdownIt from 'markdown-it'
import type { SourceRef } from './api'
import { sourceLabel } from './knowledge'

// html: false → raw HTML in model output is escaped, not rendered (XSS-safe).
const md = new MarkdownIt({ html: false, linkify: true, breaks: true })

// Open links in a new tab without giving the target access to window.opener.
const defaultLinkOpen =
  md.renderer.rules.link_open ?? ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return defaultLinkOpen(tokens, idx, options, env, self)
}

// Citations: plain-text "[n]" with a known source becomes a link (code spans/blocks are separate tokens and stay untouched).
md.core.ruler.after('text_join', 'citations', (state) => {
  const sources = (state.env as { sources?: SourceRef[] }).sources
  if (!sources?.length) return
  const byN = new Map(sources.map((s) => [s.n, s]))
  for (const block of state.tokens) {
    if (block.type !== 'inline' || !block.children) continue
    const out: typeof block.children = []
    for (const tok of block.children) {
      if (tok.type !== 'text' || !tok.content.includes('[')) {
        out.push(tok)
        continue
      }
      const re = /\[(\d+)\]/g
      let last = 0
      for (let m = re.exec(tok.content); m; m = re.exec(tok.content)) {
        const src = byN.get(Number(m[1]))
        if (!src) continue
        if (m.index > last) out.push(Object.assign(new state.Token('text', '', 0), { content: tok.content.slice(last, m.index) }))
        out.push(Object.assign(new state.Token('citation', '', 0), { content: m[0], meta: src }))
        last = m.index + m[0].length
      }
      if (last === 0) out.push(tok)
      else if (last < tok.content.length) out.push(Object.assign(new state.Token('text', '', 0), { content: tok.content.slice(last) }))
    }
    block.children = out
  }
})
md.renderer.rules.citation = (tokens, idx) => {
  const t = tokens[idx]
  const src = t.meta as unknown as SourceRef
  const esc = md.utils.escapeHtml
  return `<a href="#" class="cite" data-cite="${src.n}" title="${esc(sourceLabel(src))}">${esc(t.content)}</a>`
}

/** Render model output; with `sources`, `[n]` markers link to the cited source (click handled by the caller via `data-cite`). */
export function renderMarkdown(text: string, sources?: SourceRef[]): string {
  return md.render(text, { sources })
}

/** Plain text for TTS: drop code blocks and markdown syntax. */
export function stripMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s{0,3}>\s?/gm, '')
    .replace(/^\s*([-*+]|\d+\.)\s+/gm, '')
    .replace(/^\s*([-*_]\s*){3,}$/gm, '')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .replace(/(\*|_)(.+?)\1/g, '$2')
    .replace(/~~(.+?)~~/g, '$1')
    .replace(/\|/g, ' ')
    .replace(/[ \t]+/g, ' ')
    .replace(/\n{2,}/g, '\n')
    .trim()
}
