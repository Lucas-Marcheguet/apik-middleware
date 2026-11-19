<script setup lang="ts">
import ProgressSpinner from 'primevue/progressspinner'

/** Masks its content with a spinner while `loading` is true. */
defineProps<{ loading: boolean }>()
</script>

<template>
  <div class="loading-overlay" :aria-busy="loading">
    <slot />
    <div v-if="loading" class="mask">
      <ProgressSpinner style="width: 40px; height: 40px" stroke-width="4" />
    </div>
  </div>
</template>

<style scoped>
.loading-overlay {
  position: relative;
  min-height: 80px;
}

.mask {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: color-mix(in srgb, var(--p-content-background) 70%, transparent);
}
</style>
