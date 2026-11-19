<script setup lang="ts">
/**
 * In-house SVG stacked bar chart: calls per time bucket, errors on top of
 * successes. Responsive through the viewBox; labels read the offset of the
 * ISO `start` (the server's timezone), never the browser's.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  axisTickIndexes,
  barGeometry,
  bucketFullLabel,
  bucketLabel,
  formatCount,
  type StatsBucket,
} from '@/utils/stats'

const props = defineProps<{
  buckets: StatsBucket[]
  bucket: 'hour' | 'day'
}>()

const DEFAULT_WIDTH = 600
const PLOT_HEIGHT = 80
const AXIS_HEIGHT = 16
const HEIGHT = PLOT_HEIGHT + AXIS_HEIGHT

// The viewBox follows the rendered width, so text and strokes are never stretched.
const svg = ref<SVGSVGElement | null>(null)
const width = ref(DEFAULT_WIDTH)
let observer: ResizeObserver | null = null

onMounted(() => {
  if (!svg.value || typeof ResizeObserver === 'undefined') return
  observer = new ResizeObserver((entries) => {
    const w = entries[0]?.contentRect.width
    if (w !== undefined && w > 0) width.value = w
  })
  observer.observe(svg.value)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
})

const geometry = computed(() => barGeometry(props.buckets, width.value, PLOT_HEIGHT))

const bars = computed(() =>
  props.buckets.map((b, i) => ({
    ...geometry.value.bars[i]!,
    title: `${bucketFullLabel(b.start, props.bucket)} · ${formatCount(b.success)} ok · ${formatCount(b.error)} errors`,
  })),
)

const ticks = computed(() =>
  axisTickIndexes(props.buckets.length).map((i) => {
    const bar = geometry.value.bars[i]!
    return { key: i, x: bar.x + bar.width / 2, text: bucketLabel(props.buckets[i]!.start, props.bucket) }
  }),
)

// The first label starts at its bar, the last ends at it (never clipped).
function tickAnchor(index: number): 'start' | 'middle' | 'end' {
  if (index === 0) return 'start'
  if (index === props.buckets.length - 1) return 'end'
  return 'middle'
}

const summary = computed(() => {
  const total = props.buckets.reduce((sum, b) => sum + b.success + b.error, 0)
  const errors = props.buckets.reduce((sum, b) => sum + b.error, 0)
  if (props.buckets.length === 0 || total === 0) return 'Calls over time: no calls in this period'
  const unit = props.bucket === 'hour' ? 'hourly' : 'daily'
  return `Calls over time, ${unit}: ${formatCount(total)} calls, ${formatCount(errors)} errors, peak ${formatCount(geometry.value.yMax)} per ${props.bucket}`
})
</script>

<template>
  <svg
    ref="svg"
    class="chart"
    :viewBox="`0 0 ${width} ${HEIGHT}`"
    role="img"
    :aria-label="summary"
  >
    <defs>
      <!-- Errors are hatched: told apart from successes without relying on colour. -->
      <pattern id="errors-hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="4" height="4" class="error-base" />
        <line x1="0" y1="0" x2="0" y2="4" class="error-line" />
      </pattern>
    </defs>
    <line class="baseline" x1="0" :x2="width" :y1="PLOT_HEIGHT" :y2="PLOT_HEIGHT" />
    <g v-for="(bar, i) in bars" :key="i">
      <title>{{ bar.title }}</title>
      <rect class="hit" :x="bar.x" y="0" :width="bar.width" :height="PLOT_HEIGHT" />
      <rect
        v-if="bar.successHeight > 0"
        class="success"
        :x="bar.x"
        :y="bar.successY"
        :width="bar.width"
        :height="bar.successHeight"
      />
      <rect
        v-if="bar.errorHeight > 0"
        class="error"
        :x="bar.x"
        :y="bar.errorY"
        :width="bar.width"
        :height="bar.errorHeight"
      />
    </g>
    <text
      v-for="tick in ticks"
      :key="tick.key"
      class="tick"
      :x="tick.x"
      :y="HEIGHT - 3"
      :text-anchor="tickAnchor(tick.key)"
    >
      {{ tick.text }}
    </text>
  </svg>
</template>

<style scoped>
.chart {
  display: block;
  width: 100%;
  height: 96px;
}

.baseline {
  stroke: var(--app-border);
  stroke-width: 1;
}

.hit {
  fill: transparent;
}

.success {
  fill: var(--p-green-500);
}

.error {
  fill: url(#errors-hatch);
}

.error-base {
  fill: var(--p-red-500);
}

.error-line {
  stroke: rgb(255 255 255 / 0.6);
  stroke-width: 1.5;
}

.tick {
  fill: var(--app-muted);
  font-size: 10px;
}
</style>
