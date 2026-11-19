/** Pure helpers of the Logs statistics zone (KPIs and stacked bar chart). */

export interface StatsBucket {
  start: string
  success: number
  error: number
}

/** Integer with a space as thousands separator: 1234 -> "1 234". */
export function formatCount(value: number): string {
  const rounded = Math.round(value)
  const digits = String(Math.abs(rounded)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
  return rounded < 0 ? `-${digits}` : digits
}

/** error_count / count as a percentage with one decimal; "—" when there is no call. */
export function formatErrorRate(errorCount: number, count: number): string {
  if (!(count > 0)) return '—'
  return `${((errorCount / count) * 100).toFixed(1)}%`
}

/** Median duration in ms, "—" when unknown. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  return `${formatCount(ms)} ms`
}

const ISO_RE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/**
 * Wall-clock label of an ISO string, read from the string itself so the
 * server's offset is kept (no shift to the browser's zone).
 * hour -> "14:00", day -> "18 Nov"; the raw text when it cannot be read.
 */
export function bucketLabel(start: string, bucket: 'hour' | 'day'): string {
  const m = ISO_RE.exec(start)
  if (!m) return start
  if (bucket === 'hour') return `${m[4]}:${m[5]}`
  const month = MONTHS[Number(m[2]) - 1]
  return month ? `${Number(m[3])} ${month}` : start
}

/** Full wall-clock label for tooltips: "2026-11-18 14:00" (hour) or "2026-11-18" (day). */
export function bucketFullLabel(start: string, bucket: 'hour' | 'day'): string {
  const m = ISO_RE.exec(start)
  if (!m) return start
  const date = `${m[1]}-${m[2]}-${m[3]}`
  return bucket === 'hour' ? `${date} ${m[4]}:${m[5]}` : date
}

/** Indexes of the buckets that get an x-axis label: about `target` evenly spaced ones, always the first. */
export function axisTickIndexes(length: number, target = 6): number[] {
  if (length <= 0 || target <= 0) return []
  if (length <= target) return Array.from({ length }, (_, i) => i)
  const step = Math.ceil(length / target)
  const ticks: number[] = []
  for (let i = 0; i < length; i += step) ticks.push(i)
  return ticks
}

export interface BarGeometry {
  x: number
  width: number
  /** Top of the success segment (below the error one). */
  successY: number
  successHeight: number
  errorY: number
  errorHeight: number
}

/** Widest a single bar gets, so a lone bucket is not a 600 px block. */
export const MAX_BAR_WIDTH = 48

/**
 * Stacked bars in a `width` x `height` plot: success at the bottom, errors on
 * top. The y scale is max(1, tallest total), so all-zero data gives empty bars.
 * Bars are at most MAX_BAR_WIDTH wide and centred in their slot; anything that
 * is not a finite positive number counts as 0.
 */
export function barGeometry(
  buckets: StatsBucket[],
  width: number,
  height: number,
): { bars: BarGeometry[]; yMax: number } {
  const n = (v: number) => (Number.isFinite(v) && v > 0 ? v : 0)
  const yMax = Math.max(1, ...buckets.map((b) => n(b.success) + n(b.error)))
  const slot = buckets.length > 0 && n(width) > 0 ? width / buckets.length : 0
  const gap = slot > 3 ? Math.min(2, slot * 0.2) : 0
  const barWidth = Math.min(MAX_BAR_WIDTH, Math.max(0, slot - gap))
  const bars = buckets.map((b, i) => {
    const successHeight = (n(b.success) / yMax) * height
    const errorHeight = (n(b.error) / yMax) * height
    return {
      x: i * slot + (slot - barWidth) / 2,
      width: barWidth,
      successY: height - successHeight,
      successHeight,
      errorY: height - successHeight - errorHeight,
      errorHeight,
    }
  })
  return { bars, yMax }
}
