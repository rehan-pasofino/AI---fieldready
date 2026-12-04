<script setup lang="ts">
import AppLayout from '../components/layout/AppLayout.vue'
import MeetingChat from '../components/meetings/MeetingChat.vue'

const STARTERS = [
  'What were the key decisions across our recent meetings?',
  "What's still open from our last meeting?",
  'What have we said about the schedule lately?',
]
</script>

<template>
  <AppLayout>
    <div class="ask">
      <p class="muted">
        Answers come straight from your meeting record — summaries and transcripts —
        with quotes you can check.
      </p>
      <MeetingChat :starters="STARTERS" fill />
    </div>
  </AppLayout>
</template>

<style scoped>
.ask {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  max-width: var(--readable-max-width);
  /* Fill the content area (SOP-chat pattern): composer always on-screen,
     thread scrolls. Desktop has no bottom nav. */
  height: calc(100dvh - var(--topbar-height) - 2 * var(--gutter-page));
}
.muted { color: var(--text-muted); font: var(--text-body-sm); }

/* Mobile: also subtract the sticky bottom nav (+ safe area) and the smaller
   content padding, so the chat covers the whole page. */
@media (max-width: 1023px) {
  .ask {
    height: calc(
      100dvh - var(--topbar-height) - var(--bottomnav-height) -
        env(safe-area-inset-bottom) - 2 * var(--space-4)
    );
  }
}
</style>
