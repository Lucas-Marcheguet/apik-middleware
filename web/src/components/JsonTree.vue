<script setup lang="ts">
/**
 * Collapsible JSON viewer. At the root, a string is parsed as JSON; text that is
 * not valid JSON (e.g. a truncated body) is shown as is in a <pre>. Recursive:
 * each non-empty object or array is a JsonTree; primitive leaves are rendered
 * inline by their parent. Large bodies stay responsive: a container shows at
 * most JSON_PAGE_SIZE children at a time ("Show N more"), and one with more than
 * JSON_COLLAPSE_ABOVE entries starts collapsed. Text is rendered through
 * interpolation only.
 */
import { computed, ref } from 'vue'

import {
  JSON_PAGE_SIZE,
  collapsedSummary,
  isJsonBranch,
  jsonEntries,
  jsonLeaf,
  jsonPage,
  parseJsonBody,
  startsExpanded,
  type ParsedJsonBody,
} from '@/utils/json'

defineOptions({ name: 'JsonTree' })

const props = withDefaults(
  defineProps<{
    value: unknown
    /** Objects and arrays at this nesting level or deeper start collapsed (root = 0). */
    collapsedDepth?: number
    /** Internal: nesting level of this node. */
    depth?: number
    /** Internal: key of this node in its parent object (none for array items). */
    name?: string
    /** Internal: last child of its parent (no trailing comma). */
    last?: boolean
  }>(),
  { collapsedDepth: 2, depth: 0, name: undefined, last: true },
)

const parsed = computed<ParsedJsonBody>(() =>
  props.depth === 0 && typeof props.value === 'string'
    ? parseJsonBody(props.value)
    : { ok: true, value: props.value },
)
const node = computed(() => (parsed.value.ok ? parsed.value.value : undefined))
const entries = computed(() => jsonEntries(node.value))
const isArray = computed(() => Array.isArray(node.value))
/** Only a non-empty object or array gets a toggle (a primitive can only be the root here). */
const isBranch = computed(() => isJsonBranch(node.value))
const openBracket = computed(() => (isArray.value ? '[' : '{'))
const closeBracket = computed(() => (isArray.value ? ']' : '}'))
const summary = computed(() => collapsedSummary(node.value))
const leaf = computed(() => jsonLeaf(node.value))
const keyLabel = computed(() => (props.name === undefined ? null : JSON.stringify(props.name)))

const expanded = ref(startsExpanded(props.depth, props.collapsedDepth, entries.value.length))
const limit = ref(JSON_PAGE_SIZE)
const page = computed(() => jsonPage(entries.value, limit.value))

/** The shown children: branches become JsonTree nodes, leaves are rendered here. */
const children = computed(() =>
  page.value.shown.map(([key, value], index) => {
    const branch = isJsonBranch(value)
    return {
      key,
      value,
      branch,
      name: isArray.value ? undefined : key,
      label: isArray.value ? null : JSON.stringify(key),
      leaf: branch ? null : jsonLeaf(value),
      last: index === entries.value.length - 1,
    }
  }),
)
</script>

<template>
  <pre v-if="!parsed.ok" class="json-raw">{{ parsed.text }}</pre>
  <div v-else :class="['json-node', { 'json-tree': depth === 0 }]">
    <template v-if="isBranch">
      <div class="json-line">
        <button type="button" class="json-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
          <span
            :class="['pi', expanded ? 'pi-chevron-down' : 'pi-chevron-right', 'json-caret']"
            aria-hidden="true"
          />
          <template v-if="keyLabel !== null">
            <span class="json-key">{{ keyLabel }}</span><span class="json-punct">: </span>
          </template>
          <span class="json-punct">{{ openBracket }}</span>
          <template v-if="!expanded">
            <span class="json-punct">…{{ closeBracket }}</span>
            <span class="json-summary">{{ summary }}</span>
          </template>
        </button>
        <span v-if="!expanded && !last" class="json-punct">,</span>
      </div>
      <template v-if="expanded">
        <div class="json-children">
          <template v-for="child in children" :key="child.key">
            <JsonTree
              v-if="child.branch"
              :value="child.value"
              :name="child.name"
              :depth="depth + 1"
              :collapsed-depth="collapsedDepth"
              :last="child.last"
            />
            <div v-else-if="child.leaf" class="json-line json-leaf">
              <template v-if="child.label !== null">
                <span class="json-key">{{ child.label }}</span><span class="json-punct">: </span>
              </template>
              <span :class="`json-${child.leaf.kind}`">{{ child.leaf.text }}</span><span v-if="!child.last" class="json-punct">,</span>
            </div>
          </template>
          <div v-if="page.remaining > 0" class="json-line json-leaf">
            <button type="button" class="json-more" @click="limit += JSON_PAGE_SIZE">
              Show {{ page.nextCount }} more
            </button>
          </div>
        </div>
        <div class="json-line json-close">
          <span class="json-punct">{{ closeBracket }}</span><span v-if="!last" class="json-punct">,</span>
        </div>
      </template>
    </template>
    <div v-else class="json-line json-leaf">
      <template v-if="keyLabel !== null">
        <span class="json-key">{{ keyLabel }}</span><span class="json-punct">: </span>
      </template>
      <span :class="`json-${leaf.kind}`">{{ leaf.text }}</span><span v-if="!last" class="json-punct">,</span>
    </div>
  </div>
</template>

<style scoped>
.json-tree,
.json-raw {
  margin: 0;
  padding: 12px;
  max-height: 480px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.85rem;
  line-height: 1.55;
  background: var(--app-subtle);
  border: 1px solid var(--app-border);
  border-radius: var(--p-content-border-radius);
}

.json-raw {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.json-line {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Leaves and closing brackets line up with the text after a toggle's caret. */
.json-leaf,
.json-close {
  padding-left: 1.1rem;
}

.json-children {
  margin-left: 0.45rem;
  padding-left: 0.65rem;
  border-left: 1px solid var(--app-border);
}

.json-toggle {
  display: inline;
  padding: 0;
  border: 0;
  border-radius: 4px;
  font: inherit;
  color: inherit;
  text-align: left;
  background: none;
  cursor: pointer;
}

.json-toggle:hover .json-punct {
  color: var(--p-text-color);
}

.json-more {
  padding: 0;
  border: 0;
  border-radius: 4px;
  font: inherit;
  color: var(--p-primary-color);
  background: none;
  cursor: pointer;
}

.json-more:hover {
  text-decoration: underline;
}

.json-toggle:focus-visible,
.json-more:focus-visible {
  outline: 2px solid var(--p-primary-color);
  outline-offset: 1px;
}

.json-caret {
  display: inline-block;
  width: 1.1rem;
  font-size: 0.65rem;
  color: var(--app-muted);
}

.json-key {
  color: var(--app-accent-text);
}

.json-punct,
.json-empty {
  color: var(--app-muted);
}

.json-summary {
  margin-left: 6px;
  font-style: italic;
  color: var(--app-muted);
}

.json-string {
  color: var(--p-green-700);
}

.json-number {
  color: var(--p-sky-700);
}

.json-boolean {
  color: var(--p-orange-700);
}

.json-null {
  color: var(--p-purple-600);
}

.app-dark .json-string {
  color: var(--p-green-400);
}

.app-dark .json-number {
  color: var(--p-sky-400);
}

.app-dark .json-boolean {
  color: var(--p-orange-400);
}

.app-dark .json-null {
  color: var(--p-purple-300);
}
</style>
