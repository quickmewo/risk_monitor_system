/**
 * Minimal country context store using Vue reactivity.
 * No Pinia dependency required.
 */
import { ref } from 'vue'

const STORAGE_KEY = 'selected_country'

const ALLOWED = new Set(['NG', 'ID', 'BD'])

export const AVAILABLE_COUNTRIES = [
  { code: 'NG', label: 'Nigeria' },
  { code: 'ID', label: 'Indonesia' },
  { code: 'BD', label: 'Bangladesh' },
]

function _read(): string {
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored && ALLOWED.has(stored.trim().toUpperCase())) {
    return stored.trim().toUpperCase()
  }
  return 'ID'
}

function _persist(code: string): void {
  localStorage.setItem(STORAGE_KEY, code)
}

export const currentCountry = ref<string>(_read())

export function setCountry(code: string): void {
  const c = code.trim().toUpperCase()
  currentCountry.value = ALLOWED.has(c) ? c : 'ID'
  _persist(currentCountry.value)
}

export function getCountry(): string {
  return currentCountry.value
}

/**
 * Read country from URL query param on startup.
 * Priority: URL ?country=  →  localStorage  →  default NG
 * Invalid URL value → silently ignored (keeps current value).
 * Must be called after router is ready (use in App.vue setup).
 */
export function initCountryFromUrl(): void {
  const params = new URLSearchParams(window.location.search)
  const urlCountry = params.get('country')
  if (urlCountry) {
    const normalized = urlCountry.trim().toUpperCase()
    if (ALLOWED.has(normalized)) {
      currentCountry.value = normalized
      _persist(normalized)
    }
    // invalid URL country → ignore, keep whatever was in currentCountry / localStorage
  }
}
