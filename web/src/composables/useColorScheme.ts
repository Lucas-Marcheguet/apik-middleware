import { ref, watch } from 'vue'

import { DARK_MODE_CLASS } from '@/theme'

type ColorScheme = 'light' | 'dark'

const STORAGE_KEY = 'apik-middleware-ui.color-scheme'

/** Stored choice first, then the OS preference. */
function initialScheme(): ColorScheme {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored === 'light' || stored === 'dark') return stored
  } catch {
    // Storage unavailable: fall back to the OS preference.
  }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

function apply(scheme: ColorScheme): void {
  document.documentElement.classList.toggle(DARK_MODE_CLASS, scheme === 'dark')
}

// Module state: applied as soon as main.ts imports this module, before mount,
// so the page never flashes in the wrong scheme.
const scheme = ref<ColorScheme>(initialScheme())
apply(scheme.value)

// Only an explicit toggle is stored: until then the OS preference applies.
watch(scheme, (value) => {
  apply(value)
  try {
    localStorage.setItem(STORAGE_KEY, value)
  } catch {
    // The choice then only lasts until the page is reloaded.
  }
})

export function useColorScheme() {
  return {
    scheme,
    toggle: () => {
      scheme.value = scheme.value === 'dark' ? 'light' : 'dark'
    },
  }
}
