import type { ConfirmationServiceMethods } from 'primevue/confirmationservice'
import type { ToastMessageOptions } from 'primevue/toast'
import type { ToastServiceMethods } from 'primevue/toastservice'

// PrimeVue's useToast() / useConfirm() only work inside a component setup.
// The services are captured once at startup (main.ts) so that plain modules
// (API client callbacks, utils) can raise toasts and confirmations too.
let toastService: ToastServiceMethods | null = null
let confirmService: ConfirmationServiceMethods | null = null

export function configureFeedback(services: {
  toast: ToastServiceMethods
  confirm: ConfirmationServiceMethods
}): void {
  toastService = services.toast
  confirmService = services.confirm
}

function show(message: ToastMessageOptions): void {
  if (!toastService) throw new Error('configureFeedback() was not called')
  toastService.add(message)
}

/** Short toast notifications (the <Toast /> host lives in App.vue). */
export const notify = {
  success: (summary: string) => show({ severity: 'success', summary, life: 3000 }),
  warn: (summary: string) => show({ severity: 'warn', summary, life: 4000 }),
  error: (summary: string) => show({ severity: 'error', summary, life: 6000 }),
}

/**
 * Ask for confirmation of a destructive action (the <ConfirmDialog /> host
 * lives in App.vue). Resolves to true when accepted, false when cancelled or
 * dismissed (close button, Escape).
 */
export function confirmAction(options: {
  header: string
  message: string
  acceptLabel: string
}): Promise<boolean> {
  if (!confirmService) throw new Error('configureFeedback() was not called')
  const service = confirmService
  return new Promise((resolve) => {
    service.require({
      header: options.header,
      message: options.message,
      icon: 'pi pi-exclamation-triangle',
      acceptProps: { label: options.acceptLabel, severity: 'danger' },
      rejectProps: { label: 'Cancel', severity: 'secondary', outlined: true },
      // Only the first call settles the promise: accept/reject run before onHide.
      accept: () => resolve(true),
      reject: () => resolve(false),
      onHide: () => resolve(false),
    })
  })
}
