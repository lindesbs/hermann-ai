import { ref } from 'vue'

const KEY = 'hermann.token'

function load(): string {
  try {
    return localStorage.getItem(KEY) ?? ''
  } catch {
    return ''
  }
}

/** API token (Bearer). Empty string = not set. */
export const token = ref(load())
/** True when the token dialog should be shown (missing token or 401). */
export const tokenRequired = ref(token.value === '')

export function setToken(value: string): void {
  token.value = value.trim()
  localStorage.setItem(KEY, token.value)
  tokenRequired.value = token.value === ''
}

export function forgetToken(): void {
  token.value = ''
  localStorage.removeItem(KEY)
  tokenRequired.value = true
}

/** Called by the API layer on any 401. */
export function markUnauthorized(): void {
  tokenRequired.value = true
}
