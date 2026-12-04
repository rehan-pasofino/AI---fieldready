<script setup lang="ts">
import { X } from 'lucide-vue-next'
import { nextTick, ref, useId, watch } from 'vue'

import IconButton from './IconButton.vue'

// Controlled modal dialog. Port of the aicg-design `feedback/Dialog.jsx` with
// Vue-native additions: Teleport to <body>, focus trap, and scroll lock.
//
// Deliberately does NOT consume `useDismissable`: that composable is
// uncontrolled and provides neither a focus trap nor scroll lock, both of which
// a modal requires. Forcing reuse would couple a lightweight popover helper to
// modal concerns for a net increase in complexity. The shared ideas
// (Esc-to-close, focus-restore) are a few lines each — cheaper duplicated here.
interface DialogProps {
  title?: string
  description?: string
  width?: number
  closeOnScrim?: boolean
}

const props = withDefaults(defineProps<DialogProps>(), {
  width: 480,
  closeOnScrim: true,
})

const open = defineModel<boolean>('open', { default: false })
const emit = defineEmits<{ close: [] }>()

const panel = ref<HTMLElement | null>(null)
const titleId = useId()
const descId = useId()

let previouslyFocused: HTMLElement | null = null
let prevBodyOverflow = ''

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'

function focusables(): HTMLElement[] {
  if (!panel.value) return []
  return Array.from(panel.value.querySelectorAll<HTMLElement>(FOCUSABLE))
}

function requestClose() {
  open.value = false
  emit('close')
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.stopPropagation()
    requestClose()
    return
  }
  if (e.key !== 'Tab') return
  // Focus trap: wrap Tab / Shift+Tab at the panel boundary.
  const items = focusables()
  if (items.length === 0) {
    e.preventDefault()
    panel.value?.focus()
    return
  }
  const first = items[0]
  const last = items[items.length - 1]
  const active = document.activeElement as HTMLElement | null
  if (e.shiftKey && (active === first || !panel.value?.contains(active))) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && active === last) {
    e.preventDefault()
    first.focus()
  }
}

function onScrimClick() {
  if (props.closeOnScrim) requestClose()
}

watch(open, async (isOpen) => {
  if (isOpen) {
    previouslyFocused = document.activeElement as HTMLElement | null
    prevBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    await nextTick()
    ;(focusables()[0] ?? panel.value)?.focus()
  } else {
    document.body.style.overflow = prevBodyOverflow
    previouslyFocused?.focus()
    previouslyFocused = null
  }
})
</script>

<template>
  <Teleport to="body">
    <Transition name="dialog">
      <div
        v-if="open"
        class="dialog-scrim"
        @click.self="onScrimClick"
        @keydown="onKeydown"
      >
        <div
          ref="panel"
          class="dialog-panel"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="title ? titleId : undefined"
          :aria-describedby="description ? descId : undefined"
          tabindex="-1"
          :style="{ width: `${width}px` }"
        >
          <header class="dialog-head">
            <div class="dialog-headings">
              <h2 v-if="title" :id="titleId" class="dialog-title">{{ title }}</h2>
              <p v-if="description" :id="descId" class="dialog-desc">{{ description }}</p>
            </div>
            <IconButton label="Close" variant="ghost" size="sm" @click="requestClose">
              <X aria-hidden="true" />
            </IconButton>
          </header>

          <div class="dialog-body">
            <slot />
          </div>

          <footer v-if="$slots.footer" class="dialog-footer">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.dialog-scrim {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-4);
  background: rgba(5, 13, 36, 0.55);
  backdrop-filter: blur(var(--blur-sm));
}

.dialog-panel {
  max-width: calc(100vw - var(--space-8));
  max-height: calc(100dvh - var(--space-8));
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  padding: var(--space-6);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-xl);
}

.dialog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
}
.dialog-headings {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}
.dialog-title {
  font: var(--text-h4);
  color: var(--text-strong);
}
.dialog-desc {
  font: var(--text-body-sm);
  color: var(--text-muted);
}

.dialog-body {
  font: var(--text-body-md);
  color: var(--text-body);
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}

/* Motion — scrim fades, panel fades + rises 8px. No bounce.
   Reduced-motion is neutralized globally in base.css. */
.dialog-enter-active,
.dialog-leave-active {
  transition: opacity var(--dur-normal) var(--ease-out);
}
.dialog-enter-active .dialog-panel,
.dialog-leave-active .dialog-panel {
  transition: transform var(--dur-normal) var(--ease-out);
}
.dialog-enter-from,
.dialog-leave-to {
  opacity: 0;
}
.dialog-enter-from .dialog-panel,
.dialog-leave-to .dialog-panel {
  transform: translateY(8px);
}
</style>
