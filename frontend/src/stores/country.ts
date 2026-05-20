import { computed, ref } from 'vue'
import { getDimensionOptions } from '../api/dimensions'

const STORAGE_KEY = 'selected_country'
const COUNTRY_LABELS: Record<string, string> = {
  ID: 'Indonesia',
  BD: 'Bangladesh',
  NG: 'Nigeria',
}

const availableCountryCodes = ref<string[]>([])
const pendingUrlCountry = ref<string | null>(null)

function normalizeCountry(code: string | null | undefined): string | null {
  const normalized = code?.trim().toUpperCase()
  return normalized || null
}

function readStoredCountry(): string | null {
  return normalizeCountry(localStorage.getItem(STORAGE_KEY))
}

function persist(code: string): void {
  localStorage.setItem(STORAGE_KEY, code)
}

function preferredCountry(): string | null {
  return pendingUrlCountry.value || readStoredCountry()
}

function fallbackCountry(): string {
  return availableCountryCodes.value[0] || 'ID'
}

export const currentCountry = ref<string>('ID')

export const AVAILABLE_COUNTRIES = computed(() =>
  availableCountryCodes.value.map((code) => ({
    code,
    label: COUNTRY_LABELS[code] || code,
  })),
)

export function setCountry(code: string): void {
  const normalized = normalizeCountry(code)
  const next = normalized && availableCountryCodes.value.includes(normalized)
    ? normalized
    : fallbackCountry()
  currentCountry.value = next
  persist(next)
}

export function getCountry(): string {
  return currentCountry.value
}

export function initCountryFromUrl(): void {
  const params = new URLSearchParams(window.location.search)
  pendingUrlCountry.value = normalizeCountry(params.get('country'))
}

export async function loadAvailableCountries(): Promise<void> {
  const dimensionOptions = await getDimensionOptions(preferredCountry() || undefined)
  const countries = Array.from(new Set((dimensionOptions.country || []).map((code) => code.trim().toUpperCase()).filter(Boolean)))
  availableCountryCodes.value = countries.length ? countries : ['ID']
  const preferred = preferredCountry()
  if (preferred && availableCountryCodes.value.includes(preferred)) {
    currentCountry.value = preferred
    persist(preferred)
    return
  }
  currentCountry.value = fallbackCountry()
  persist(currentCountry.value)
}
