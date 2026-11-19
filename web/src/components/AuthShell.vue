<script setup lang="ts">
/** Frame of the signed-out pages (sign in, sign up). */
defineProps<{ title: string; subtitle?: string }>()
</script>

<template>
  <div class="auth-page">
    <div class="auth-box">
      <div class="brand">
        <span class="logo" aria-hidden="true"><span class="pi pi-arrow-right-arrow-left" /></span>
        <span class="name">apik-middleware</span>
      </div>
      <div class="card">
        <h1>{{ title }}</h1>
        <p v-if="subtitle" class="subtitle">{{ subtitle }}</p>
        <slot />
      </div>
      <p v-if="$slots.footer" class="footer"><slot name="footer" /></p>
    </div>
  </div>
</template>

<style scoped>
.auth-page {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px 16px;
  background:
    radial-gradient(
      ellipse 80% 50% at 50% -10%,
      color-mix(in srgb, var(--p-primary-color) 18%, transparent),
      transparent
    ),
    var(--app-bg);
}

.auth-box {
  width: 100%;
  max-width: 400px;
}

.brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-bottom: 24px;
}

.logo {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  color: var(--p-primary-contrast-color);
  background: linear-gradient(135deg, var(--p-primary-400), var(--p-primary-700));
}

.name {
  font-size: 1.25rem;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.card {
  padding: 28px;
  border: 1px solid var(--app-border);
  border-radius: 16px;
  background-color: var(--app-panel);
  box-shadow: 0 10px 30px -10px rgb(15 23 42 / 18%);
}

h1 {
  font-size: 1.35rem;
  font-weight: 700;
}

.subtitle {
  margin: 6px 0 24px;
  color: var(--app-muted);
}

.footer {
  margin: 20px 0 0;
  text-align: center;
  color: var(--app-muted);
}

.footer :deep(a) {
  color: var(--p-primary-color);
  font-weight: 500;
  text-decoration: none;
}

.footer :deep(a:hover) {
  text-decoration: underline;
}
</style>
