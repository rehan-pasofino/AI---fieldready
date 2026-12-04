<script setup lang="ts">
// Docked meeting chat — a bar pinned to the bottom of the screen that survives
// scrolling (desktop: position fixed; mobile: in-flow inside AppLayout's
// sticky bottom stack, fused above the bottom nav). Bar state shows only the
// pill composer; asking auto-expands an upward panel with the conversation,
// minimizable back to the bar (thread retained — MeetingChat stays mounted,
// its thread is just hidden).
//
// Deliberately NON-modal: no backdrop, scroll lock, focus trap, or Teleport —
// the user can scroll the action items while an answer streams. Esc is
// element-scoped (fires only with focus inside the dock) so it never fights
// Dialog's document-level Esc. useDismissable is a poor fit here: its
// outside-click-close would minimize the panel on every page tap.
import { ChevronDown, ChevronUp } from 'lucide-vue-next'
import { ref } from 'vue'

import IconButton from '../ui/IconButton.vue'
import MeetingChat from './MeetingChat.vue'

defineProps<{ meetingId: string }>()

const expanded = ref(false)
const hasAsked = ref(false)

function onAsked() {
  hasAsked.value = true
  expanded.value = true
}
</script>

<template>
  <div
    class="dock"
    :class="{ 'dock--expanded': expanded }"
    @keydown.escape="expanded = false"
  >
    <div class="dock-inner">
      <div v-if="expanded" class="dock-head">
        <span class="dock-title label">Conversation</span>
        <IconButton label="Minimize chat" aria-expanded="true" @click="expanded = false">
          <ChevronDown />
        </IconButton>
      </div>
      <div class="dock-row">
        <IconButton
          v-if="hasAsked && !expanded"
          class="dock-expand"
          label="Show conversation"
          aria-expanded="false"
          @click="expanded = true"
        >
          <ChevronUp />
        </IconButton>
        <MeetingChat
          class="dock-chat"
          :meeting-id="meetingId"
          :show-thread="expanded"
          @asked="onAsked"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.dock {
  position: fixed;
  left: var(--sidebar-width);
  right: 0;
  bottom: 0;
  z-index: var(--z-sticky); /* below dropdowns/dialogs/toasts */
  /* Soft fade so content scrolling under the bar doesn't collide with the pill */
  background: linear-gradient(transparent, var(--surface-app) 38%);
  padding: var(--space-4) 0 var(--space-3);
  pointer-events: none; /* the gradient must not eat page clicks… */
}
.dock-inner {
  pointer-events: auto; /* …but the bar content is interactive */
  max-width: var(--content-max-width);
  margin: 0 auto;
  padding-inline: var(--gutter-page);
}

/* Expanded: the inner column becomes a raised card growing upward. Its height
   is capped so the card never reaches the topbar — the gap above it matches
   the gap below (the dock's own bottom padding). When the cap bites, the
   flex column shrinks the thread (which scrolls); header + composer keep
   their height. */
.dock--expanded .dock-inner {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-bottom: none;
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  box-shadow: var(--shadow-lg);
  padding: var(--space-2) var(--space-4) var(--space-3);
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - var(--topbar-height) - 2 * var(--space-3));
}
.dock--expanded .dock-head {
  flex-shrink: 0;
}
.dock--expanded .dock-row {
  min-height: 0;
  align-items: stretch;
}
.dock--expanded .dock-chat {
  min-height: 0;
}
.dock--expanded :deep(.mchat-composer) {
  flex-shrink: 0;
}
.dock--expanded {
  padding-top: 0;
  background: none;
}
/* Content-hugging: short threads take only the height they need; long ones
   cap and scroll. min-height keeps the status-only state from looking cramped. */
.dock--expanded :deep(.mchat-thread) {
  min-height: 72px;
  max-height: min(60dvh, 560px);
  padding-top: var(--space-2);
}

/* Header styled like the page cards' section labels: uppercase muted eyebrow
   over a full-bleed rule (negative margins reach the card edges). */
.dock-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: var(--space-1);
  margin-inline: calc(-1 * var(--space-4));
  padding-inline: var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.dock-title {
  color: var(--text-muted);
}

.dock-row {
  display: flex;
  align-items: flex-end;
  gap: var(--space-2);
}
.dock-chat {
  flex: 1;
  min-width: 0;
}
/* Narrow bar: keep the placeholder on one line instead of wrapping + clipping */
.dock :deep(.field-textarea)::placeholder {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* Mobile: the dock renders in-flow INSIDE AppLayout's sticky bottom stack,
   directly above the nav — one fused unit, no offset math, overlap impossible. */
@media (max-width: 1023px) {
  .dock {
    position: static;
    pointer-events: auto;
    background: var(--surface-card);
    border-top: 1px solid var(--border-subtle);
    padding: var(--space-3) var(--space-4);
  }
  .dock-inner {
    padding-inline: 0;
  }
  /* Expanded: the conversation floats as a rounded card (all four corners)
     with side margins + a gap above the nav, matching the page's AppCards. */
  .dock--expanded {
    background: none;
    border-top: none;
    padding: 0 var(--space-3) var(--space-3);
  }
  .dock--expanded .dock-inner {
    border-bottom: 1px solid var(--border-subtle);
    border-radius: var(--radius-lg);
    /* Cap between topbar and nav: gap above the card == gap below it */
    max-height: calc(
      100dvh - var(--topbar-height) - var(--bottomnav-height) -
        env(safe-area-inset-bottom, 0px) - 2 * var(--space-3)
    );
  }
  /* The card's cap is the only height limit on mobile — a long thread fills
     the full topbar-to-nav span (symmetric gaps) instead of stopping at the
     desktop 60dvh rule. */
  .dock--expanded :deep(.mchat-thread) {
    max-height: none;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .dock--expanded .dock-inner {
    animation: dock-rise var(--dur-fast) var(--ease-standard);
  }
  @keyframes dock-rise {
    from {
      transform: translateY(8px);
      opacity: 0.6;
    }
    to {
      transform: translateY(0);
      opacity: 1;
    }
  }
}
</style>
