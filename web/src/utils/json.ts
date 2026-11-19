/**
 * Pure helpers of components/JsonTree.vue. No imports: they run in the browser and in Node.
 */

export type ParsedJsonBody = { ok: true; value: unknown } | { ok: false; text: string }

/** A body parsed as JSON, or the text itself when it is not valid JSON (e.g. truncated). */
export function parseJsonBody(text: string): ParsedJsonBody {
  try {
    return { ok: true, value: JSON.parse(text) as unknown }
  } catch {
    return { ok: false, text }
  }
}

/** An object or an array: a node with children. */
export function isJsonContainer(value: unknown): value is Record<string, unknown> | unknown[] {
  return typeof value === 'object' && value !== null
}

/** Children of a container as `[key, value]`; array keys are the indexes. */
export function jsonEntries(value: unknown): [string, unknown][] {
  if (Array.isArray(value)) return value.map((item, index) => [String(index), item])
  if (isJsonContainer(value)) return Object.entries(value)
  return []
}

/** Item count shown on a collapsed container: "1 item", "3 items", "1 key", "3 keys". */
export function collapsedSummary(value: unknown): string {
  const size = jsonEntries(value).length
  const noun = Array.isArray(value) ? 'item' : 'key'
  return `${size} ${noun}${size === 1 ? '' : 's'}`
}

/** Text and token kind of a leaf (a primitive, or an empty container). */
export function jsonLeaf(value: unknown): {
  text: string
  kind: 'string' | 'number' | 'boolean' | 'null' | 'empty'
} {
  if (typeof value === 'string') return { text: JSON.stringify(value), kind: 'string' }
  if (typeof value === 'number') return { text: String(value), kind: 'number' }
  if (typeof value === 'boolean') return { text: String(value), kind: 'boolean' }
  if (value === null || value === undefined) return { text: 'null', kind: 'null' }
  return { text: Array.isArray(value) ? '[]' : '{}', kind: 'empty' }
}

/** Children rendered per container before a "Show N more" button. */
export const JSON_PAGE_SIZE = 100

/** A container with more entries than this starts collapsed, whatever its depth. */
export const JSON_COLLAPSE_ABOVE = 50

/** Whether a container starts expanded: shallow enough, and small enough. */
export function startsExpanded(depth: number, collapsedDepth: number, size: number): boolean {
  return depth < collapsedDepth && size <= JSON_COLLAPSE_ABOVE
}

/**
 * The first `limit` entries, and how many the next "Show N more" adds
 * (0 when everything is shown).
 */
export function jsonPage<T>(
  entries: T[],
  limit: number,
  pageSize = JSON_PAGE_SIZE,
): { shown: T[]; remaining: number; nextCount: number } {
  const shown = entries.slice(0, Math.max(0, limit))
  const remaining = entries.length - shown.length
  return { shown, remaining, nextCount: Math.min(pageSize, remaining) }
}

/** A non-empty object or array: rendered as its own collapsible node. */
export function isJsonBranch(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0
  return isJsonContainer(value) && Object.keys(value).length > 0
}
