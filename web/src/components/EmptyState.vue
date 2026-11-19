<script setup lang="ts">
/** Placeholder for an empty list or a missing record, with an optional call to action. */
defineProps<{ icon: string; title: string; description?: string }>()
</script>

<template>
  <div class="empty-state">
    <div class="icon"><span :class="['pi', icon]" aria-hidden="true" /></div>
    <h3>{{ title }}</h3>
    <p v-if="description">{{ description }}</p>
    <div v-if="$slots.default" class="action"><slot /></div>
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 16px;
  text-align: center;
}

.icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  margin-bottom: 16px;
  border-radius: 16px;
  color: var(--app-accent-text);
  background-color: var(--app-accent-soft);
}

.icon .pi {
  font-size: 1.5rem;
}

h3 {
  font-size: 1.05rem;
  font-weight: 600;
}

p {
  max-width: 420px;
  margin: 6px 0 0;
  color: var(--app-muted);
}

.action {
  margin-top: 20px;
}
</style>
