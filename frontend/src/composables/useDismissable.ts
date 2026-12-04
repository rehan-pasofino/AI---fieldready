import { computed, nextTick, onBeforeUnmount, ref, useId } from 'vue'
import type { ComputedRef, Ref } from 'vue'

export interface UseDismissableOptions {
  /**
   * Stable id for the popup content, wired to `aria-controls` / the content's
   * `id`. Pass an explicit value to preserve an existing id (e.g. 'notif-panel'
   * that E2E asserts on); omit to auto-generate via `useId()`.
   */
  id?: string
  /** Restore focus to the trigger when closed via Escape. Default true. */
  restoreFocus?: boolean
  /** Runs after `isOpen` flips true, before focus-in (e.g. fetch fresh data). */
  onOpen?: () => void | Promise<void>
  /** Element to focus on open. Defaults to the content element itself. */
  initialFocus?: () => HTMLElement | null | undefined
}

export interface UseDismissableReturn {
  isOpen: Readonly<Ref<boolean>>
  open: () => Promise<void>
  close: (restore?: boolean) => void
  toggle: () => void
  /** Bind `ref="triggerRef"` on the trigger element. */
  triggerRef: Ref<HTMLElement | null>
  /** Bind `ref="contentRef"` on the popup element. */
  contentRef: Ref<HTMLElement | null>
  /** Bind `:id="contentId"` on the popup element. */
  contentId: string
  /** Spread onto the trigger with `v-bind` — aria-haspopup/controls/expanded. */
  triggerAttrs: ComputedRef<{
    'aria-haspopup': 'true'
    'aria-controls': string
    'aria-expanded': boolean
  }>
}

/**
 * Reusable disclosure/overlay foundation: open state, Escape-to-close,
 * outside-click-to-close, focus-in-on-open, focus-restore-to-trigger, and the
 * trigger's ARIA wiring. Uncontrolled — it owns its own open state.
 *
 * Registers document listeners and a lifecycle hook, so it MUST be called at
 * the top level of `setup` (not lazily or conditionally).
 */
export function useDismissable(opts: UseDismissableOptions = {}): UseDismissableReturn {
  const { id, restoreFocus = true, onOpen, initialFocus } = opts

  const isOpen = ref(false)
  const triggerRef = ref<HTMLElement | null>(null)
  const contentRef = ref<HTMLElement | null>(null)
  const contentId = id ?? useId()

  async function open() {
    isOpen.value = true
    await onOpen?.()
    await nextTick()
    // Move focus into the popup: the requested element, else the content itself.
    ;(initialFocus?.() ?? contentRef.value)?.focus()
  }

  function close(restore = false) {
    if (!isOpen.value) return
    isOpen.value = false
    if (restore) triggerRef.value?.focus()
  }

  function toggle() {
    if (isOpen.value) close()
    else void open()
  }

  function onDocClick(e: MouseEvent) {
    if (!isOpen.value) return
    const target = e.target as Node | null
    // Close when the click landed outside both the trigger and the popup.
    const insideTrigger = !!target && !!triggerRef.value?.contains(target)
    const insideContent = !!target && !!contentRef.value?.contains(target)
    if (!insideTrigger && !insideContent) close(false)
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') close(restoreFocus)
  }

  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onKeydown)
  onBeforeUnmount(() => {
    document.removeEventListener('click', onDocClick)
    document.removeEventListener('keydown', onKeydown)
  })

  const triggerAttrs = computed(() => ({
    'aria-haspopup': 'true' as const,
    'aria-controls': contentId,
    'aria-expanded': isOpen.value,
  }))

  return {
    isOpen,
    open,
    close,
    toggle,
    triggerRef,
    contentRef,
    contentId,
    triggerAttrs,
  }
}
