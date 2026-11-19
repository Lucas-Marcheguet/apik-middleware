<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router'

export interface Crumb {
  label: string
  /** Omitted for the current page. */
  to?: RouteLocationRaw
}

/** Page title block: breadcrumb, title, subtitle, tags and page actions. */
defineProps<{ title: string; breadcrumb?: Crumb[] }>()
</script>

<template>
  <header class="page-header">
    <nav v-if="breadcrumb?.length" class="crumbs" aria-label="Breadcrumb">
      <template v-for="(crumb, index) in breadcrumb" :key="index">
        <span v-if="index > 0" class="pi pi-angle-right separator" aria-hidden="true" />
        <RouterLink v-if="crumb.to" :to="crumb.to">{{ crumb.label }}</RouterLink>
        <span v-else aria-current="page">{{ crumb.label }}</span>
      </template>
    </nav>
    <div class="row">
      <div class="heading">
        <div class="title-line">
          <h1>{{ title }}</h1>
          <slot name="meta" />
        </div>
        <p v-if="$slots.subtitle" class="subtitle"><slot name="subtitle" /></p>
      </div>
      <div v-if="$slots.actions" class="actions"><slot name="actions" /></div>
    </div>
  </header>
</template>

<style scoped>
.page-header {
  margin-bottom: 24px;
}

.crumbs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
  font-size: 0.875rem;
  color: var(--app-muted);
}

.crumbs a {
  color: var(--app-muted);
  text-decoration: none;
}

.crumbs a:hover {
  color: var(--p-primary-color);
}

.crumbs [aria-current] {
  color: var(--p-text-color);
}

.separator {
  font-size: 0.7rem;
}

.row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.heading {
  min-width: 0;
}

.title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

h1 {
  font-size: 1.6rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}

.subtitle {
  margin: 6px 0 0;
  color: var(--app-muted);
}

.actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
</style>
