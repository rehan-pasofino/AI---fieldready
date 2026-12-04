import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRegisterSW } from 'virtual:pwa-register/vue'

import { useToastStore } from '../stores/toasts'

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

const deferredPrompt = ref<BeforeInstallPromptEvent | null>(null)
const canInstall = ref(false)
const isOffline = ref(typeof navigator !== 'undefined' && !navigator.onLine)

/**
 * Wires the PWA lifecycle: service-worker update prompt (via the toast host),
 * offline state for the offline banner, and the install affordance.
 * Call once from the root component.
 */
export function usePwaLifecycle() {
  const toasts = useToastStore()

  const { updateServiceWorker } = useRegisterSW({
    onNeedRefresh() {
      toasts.info('A new version is available.', {
        timeout: 0,
        action: { label: 'Reload', run: () => void updateServiceWorker(true) },
      })
    },
    onOfflineReady() {
      toasts.success('Ready to work offline.')
    },
  })

  function onInstallPrompt(e: Event) {
    e.preventDefault()
    deferredPrompt.value = e as BeforeInstallPromptEvent
    canInstall.value = true
  }
  function onInstalled() {
    deferredPrompt.value = null
    canInstall.value = false
  }
  const goOffline = () => (isOffline.value = true)
  const goOnline = () => (isOffline.value = false)

  onMounted(() => {
    window.addEventListener('beforeinstallprompt', onInstallPrompt)
    window.addEventListener('appinstalled', onInstalled)
    window.addEventListener('offline', goOffline)
    window.addEventListener('online', goOnline)
  })
  onBeforeUnmount(() => {
    window.removeEventListener('beforeinstallprompt', onInstallPrompt)
    window.removeEventListener('appinstalled', onInstalled)
    window.removeEventListener('offline', goOffline)
    window.removeEventListener('online', goOnline)
  })
}

/** Consumed by the install button (topbar/settings). */
export function useInstallPrompt() {
  async function promptInstall() {
    const e = deferredPrompt.value
    if (!e) return
    await e.prompt()
    await e.userChoice
    deferredPrompt.value = null
    canInstall.value = false
  }
  return { canInstall, promptInstall }
}

export function useOffline() {
  return { isOffline }
}
