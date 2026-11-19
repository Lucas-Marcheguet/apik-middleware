<script setup lang="ts">
/**
 * Statistics zone of the Logs page: calls, error rate, median duration, the
 * calls-over-time chart and the top errors (chips that filter the list).
 */
import { computed } from 'vue'

import StackedBarChart from '@/components/charts/StackedBarChart.vue'
import type { LogStats } from '@/api/types'
import { formatCount, formatDuration, formatErrorRate } from '@/utils/stats'

export type LogStatsFailure = 'range' | 'failed'

const RANGE_MESSAGE = 'Statistics are available for periods up to 31 days'

const props = defineProps<{
  stats: LogStats | null
  loading: boolean
  failure: LogStatsFailure | null
}>()

const emit = defineEmits<{ 'filter-error': [errorName: string] }>()

const figures = computed(() => {
  const s = props.stats
  return [
    { label: 'Calls', value: s ? formatCount(s.count) : '—' },
    { label: 'Error rate', value: s ? formatErrorRate(s.error_count, s.count) : '—' },
    { label: 'Median duration', value: s ? formatDuration(s.p50_duration_ms) : '—' },
  ]
})
</script>

<template>
  <section class="kpis panel" aria-label="Statistics" :aria-busy="loading">
    <p v-if="failure === 'range'" class="message" role="status">{{ RANGE_MESSAGE }}</p>
    <p v-else-if="failure === 'failed'" class="message" role="status">Statistics unavailable</p>
    <template v-else>
      <dl class="figures">
        <div v-for="f in figures" :key="f.label" class="figure">
          <dt>{{ f.label }}</dt>
          <dd>{{ f.value }}</dd>
        </div>
      </dl>
      <div class="chart-box">
        <StackedBarChart v-if="stats" :buckets="stats.buckets" :bucket="stats.bucket" />
        <ul v-if="stats" class="legend" aria-label="Chart legend">
          <li><span class="swatch swatch-success" aria-hidden="true"></span>Success</li>
          <li><span class="swatch swatch-error" aria-hidden="true"></span>Errors (hatched)</li>
        </ul>
      </div>
      <div v-if="stats && stats.top_errors.length" class="errors">
        <span class="errors-label">Top errors</span>
        <button
          v-for="e in stats.top_errors"
          :key="e.error_name"
          type="button"
          class="chip"
          :title="`Show the ${e.error_name} errors`"
          @click="emit('filter-error', e.error_name)"
        >
          <span class="chip-name">{{ e.error_name }}</span>
          <span class="chip-count">{{ formatCount(e.count) }}</span>
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.kpis {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  grid-template-areas:
    'figures chart'
    'errors errors';
  gap: 8px 24px;
  align-items: center;
  margin-bottom: 12px;
  padding: 12px 16px;
}

.figures {
  grid-area: figures;
  display: flex;
  gap: 24px;
  margin: 0;
}

.figure dt {
  font-size: 0.75rem;
  color: var(--app-muted);
}

.figure dd {
  margin: 2px 0 0;
  font-size: 1.375rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.chart-box {
  grid-area: chart;
  min-width: 0;
  min-height: 96px;
}

.legend {
  display: flex;
  gap: 16px;
  justify-content: flex-end;
  padding: 0;
  margin: 2px 0 0;
  font-size: 0.75rem;
  color: var(--app-muted);
  list-style: none;
}

.legend li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.swatch {
  width: 12px;
  height: 12px;
  border-radius: 2px;
}

.swatch-success {
  background: var(--p-green-500);
}

.swatch-error {
  background: repeating-linear-gradient(
    45deg,
    var(--p-red-500) 0 3px,
    rgb(255 255 255 / 0.6) 3px 4.5px
  );
}

.errors {
  grid-area: errors;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.errors-label {
  font-size: 0.75rem;
  color: var(--app-muted);
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 2px 10px;
  font: inherit;
  font-size: 0.8125rem;
  color: var(--app-accent-text);
  cursor: pointer;
  background: var(--app-accent-soft);
  border: 1px solid transparent;
  border-radius: 999px;
}

.chip:hover {
  border-color: var(--app-accent-text);
}

.chip:focus-visible {
  outline: 2px solid var(--p-primary-color);
  outline-offset: 2px;
}

.chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chip-count {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.message {
  grid-column: 1 / -1;
  margin: 0;
  font-size: 0.875rem;
  color: var(--app-muted);
}

@media (max-width: 900px) {
  .kpis {
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas:
      'figures'
      'chart'
      'errors';
  }
}
</style>
