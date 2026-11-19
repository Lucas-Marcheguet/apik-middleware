<script setup lang="ts">
import ConfirmDialog from 'primevue/confirmdialog'
import Toast from 'primevue/toast'
</script>

<template>
  <RouterView />
  <!-- Hosts for notify() and confirmAction() (src/utils/feedback.ts). -->
  <Toast position="top-right" />
  <ConfirmDialog :style="{ width: '440px', maxWidth: 'calc(100vw - 32px)' }" />
</template>
