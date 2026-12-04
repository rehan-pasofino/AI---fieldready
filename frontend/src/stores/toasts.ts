import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastTone = 'success' | 'error' | 'info'

export interface ToastAction {
  label: string
  run: () => void
}

export interface Toast {
  id: number
  message: string
  tone: ToastTone
  action?: ToastAction
}

interface ToastOptions {
  timeout?: number
  action?: ToastAction
}

const DEFAULT_TIMEOUT = 3500

/** Transient feedback host — success/error/info messages announced via aria-live. */
export const useToastStore = defineStore('toasts', () => {
  const toasts = ref<Toast[]>([])
  let nextId = 1

  function push(message: string, tone: ToastTone = 'info', opts: ToastOptions = {}): number {
    const id = nextId++
    const timeout = opts.timeout ?? DEFAULT_TIMEOUT
    toasts.value = [...toasts.value, { id, message, tone, action: opts.action }]
    if (timeout > 0) setTimeout(() => dismiss(id), timeout)
    return id
  }

  function dismiss(id: number): void {
    toasts.value = toasts.value.filter((t) => t.id !== id)
  }

  // Convenience helpers
  const success = (m: string) => push(m, 'success')
  const error = (m: string) => push(m, 'error', { timeout: 5000 })
  const info = (m: string, opts?: ToastOptions) => push(m, 'info', opts)

  return { toasts, push, dismiss, success, error, info }
})
