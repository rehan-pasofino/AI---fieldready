<script setup lang="ts">
// Chat grounded in the meeting record (MI 2.0 Phase 3). With `meetingId` the
// conversation is pinned to that meeting (detail page); without it, questions
// range across every meeting the user can see (the /ask page).
import { MessagesSquare, Send } from 'lucide-vue-next'
import { nextTick, reactive, ref, watch } from 'vue'

import AppButton from '../ui/AppButton.vue'
import Textarea from '../ui/Textarea.vue'
import { apiPostStream, type StreamStatus } from '../../lib/api'
import { renderMarkdown } from '../../lib/markdown'

interface Source {
  meeting_id: string
  meeting_title: string
  meeting_date: string
  speaker: string
  quote: string
}
interface Turn {
  role: 'user' | 'assistant'
  text: string
  sources?: Source[]
  error?: boolean
  /** Streaming in: text is growing; status shows while text is empty. */
  streaming?: boolean
  status?: string
}

const props = withDefaults(
  defineProps<{
    meetingId?: string
    /** Starter questions shown before the first message */
    starters?: string[]
    /** Fill the parent column (full-page chat): thread flexes instead of capping */
    fill?: boolean
    /** Docked mode: hide the thread (incl. the welcome block) while minimized. */
    showThread?: boolean
  }>(),
  { meetingId: undefined, starters: undefined, fill: false, showThread: true },
)

const emit = defineEmits<{ asked: [] }>()

const question = ref('')
const asking = ref(false)
const thread = ref<Turn[]>([])
const threadEl = ref<HTMLElement | null>(null)

function onComposerKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    void ask()
  }
}

async function scrollThread(force = false) {
  await nextTick()
  const el = threadEl.value
  if (!el) return
  // While streaming, don't fight the user's scroll — only follow when they
  // are already near the bottom (or on an explicit jump, e.g. a new turn).
  const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120
  if (force || nearBottom) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
}

function statusLabel(status: StreamStatus): string {
  if (status.stage === 'reading') {
    const n = status.meetings?.length ?? 0
    return n === 1 ? `Reading “${status.meetings![0]}”…` : `Reading ${n} meetings…`
  }
  return props.meetingId ? 'Reading this meeting…' : 'Searching your meetings…'
}

// Re-expanding a docked thread lands at the bottom (scroll math is 0 while hidden).
watch(
  () => props.showThread,
  (visible) => {
    if (visible) void scrollThread(true)
  },
)

async function ask(text?: string) {
  const q = (text ?? question.value).trim()
  if (!q || asking.value) return
  emit('asked')
  question.value = ''
  thread.value.push({ role: 'user', text: q })
  asking.value = true

  // The assistant turn exists from the start — its status/text stream in.
  // MUST be reactive(): we keep mutating this object as deltas arrive, and
  // mutations on a raw object pushed into the thread bypass Vue's tracking —
  // the answer would render only when `asking` flips at the end.
  const turn = reactive<Turn>({ role: 'assistant', text: '', streaming: true, status: 'Thinking…' })
  thread.value.push(turn)
  await scrollThread(true)

  const body: Record<string, string> = { question: q }
  if (props.meetingId) body.meeting_id = props.meetingId
  await apiPostStream<{ answer: string; sources: Source[] }>('/api/meetings/ask/stream', body, {
    onStatus: (status) => {
      turn.status = statusLabel(status)
    },
    onDelta: (text) => {
      turn.text += text
      void scrollThread()
    },
    onDone: (data) => {
      // The done payload is authoritative — replace the accumulated text.
      turn.text = data.answer
      turn.sources = data.sources
      turn.streaming = false
      void scrollThread()
    },
    onError: (message) => {
      turn.text = message || 'Something went wrong answering that.'
      turn.error = true
      turn.streaming = false
      void scrollThread()
    },
  })
  asking.value = false
}
</script>

<template>
  <div class="mchat" :class="{ 'mchat--fill': fill }">
    <div v-show="showThread" ref="threadEl" class="mchat-thread">
      <div v-if="thread.length === 0" class="mchat-welcome">
        <span class="mchat-icon" aria-hidden="true"><MessagesSquare /></span>
        <p class="mchat-muted">
          {{ meetingId ? 'Ask anything about this meeting.' : 'Ask anything about your meetings.' }}
        </p>
        <div v-if="starters?.length" class="mchat-examples">
          <button v-for="ex in starters" :key="ex" class="mchat-example" @click="ask(ex)">
            {{ ex }}
          </button>
        </div>
      </div>

      <div v-for="(turn, i) in thread" :key="i" class="mturn" :class="`mturn--${turn.role}`">
        <div v-if="turn.role === 'user'" class="mbubble mbubble--user">{{ turn.text }}</div>
        <div v-else class="mbubble mbubble--assistant" :class="{ 'mbubble--error': turn.error }">
          <p v-if="turn.streaming && !turn.text" class="mchat-muted mchat-status">
            {{ turn.status }}
          </p>
          <div v-else class="prose" :class="{ 'prose--streaming': turn.streaming }" v-html="renderMarkdown(turn.text)" />
          <div v-if="turn.sources && turn.sources.length" class="msources">
            <p class="msources-label">From the meetings</p>
            <ul class="msource-list">
              <li v-for="(src, si) in turn.sources" :key="si" class="msource">
                <div class="msource-head">
                  <RouterLink
                    v-if="!meetingId"
                    :to="`/meetings/${src.meeting_id}`"
                    class="msource-meeting"
                  >
                    {{ src.meeting_title }}
                  </RouterLink>
                  <span v-else class="msource-meeting msource-meeting--static">
                    {{ src.meeting_title }}
                  </span>
                  <span class="msource-meta">{{ src.meeting_date }}</span>
                  <span v-if="src.speaker" class="msource-meta">· {{ src.speaker }}</span>
                </div>
                <blockquote v-if="src.quote" class="msource-quote">{{ src.quote }}</blockquote>
              </li>
            </ul>
          </div>
        </div>
      </div>

    </div>

    <form class="mchat-composer" @submit.prevent="ask()">
      <Textarea
        v-model="question"
        auto-grow
        :max-height="160"
        :rows="1"
        :placeholder="meetingId ? 'Ask about this meeting…' : 'Ask across your meetings…'"
        aria-label="Ask the meeting assistant"
        :disabled="asking"
        @keydown="onComposerKeydown"
      />
      <AppButton type="submit" :loading="asking" :disabled="asking || !question.trim()">
        <template #icon><Send /></template>
        Ask
      </AppButton>
    </form>
  </div>
</template>

<style scoped>
.mchat { display: flex; flex-direction: column; gap: var(--space-3); }
.mchat-muted { color: var(--text-muted); }

.mchat-thread {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: min(55dvh, 560px);
  overflow-y: auto;
  overscroll-behavior: contain;
}

.mchat-welcome {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-2) 0;
}
.mchat-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: var(--radius-md);
  background: var(--orange-050);
  color: var(--orange-500);
}
.mchat-icon svg { width: 20px; height: 20px; }
.mchat-examples { display: flex; flex-direction: column; gap: var(--space-2); align-items: flex-start; }
.mchat-example {
  border: 1px solid var(--border-subtle);
  background: var(--surface-card);
  border-radius: var(--radius-pill);
  padding: var(--space-2) var(--space-4);
  font: var(--fw-medium) var(--fs-sm) var(--font-body);
  color: var(--text-body);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--dur-fast) var(--ease-standard);
}
.mchat-example:hover { border-color: var(--orange-500); }

.mturn { display: flex; }
.mturn--user { justify-content: flex-end; }
.mbubble {
  max-width: 85%;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-lg);
  font-size: var(--fs-sm);
}
.mbubble--user { background: var(--navy-900); color: var(--text-on-navy); }
.mbubble--assistant { background: var(--surface-sunken); color: var(--text-body); }
.mbubble--error { background: var(--red-100); color: var(--red-500); }

/* Streaming: a soft pulse on the status line, a blinking caret on the text. */
.mchat-status { animation: mchat-pulse 1.4s ease-in-out infinite; }
@keyframes mchat-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.45; }
}
.prose--streaming::after {
  content: '▍';
  color: var(--orange-500);
  animation: mchat-blink 1s steps(2) infinite;
}
@keyframes mchat-blink {
  50% { opacity: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .mchat-status, .prose--streaming::after { animation: none; }
}

.msources { margin-top: var(--space-3); border-top: 1px solid var(--border-subtle); padding-top: var(--space-3); }
.msources-label {
  font: var(--fw-semibold) var(--fs-2xs) var(--font-ui);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--text-muted);
  margin-bottom: var(--space-2);
}
.msource-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
.msource-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-2); }
.msource-meeting {
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  color: var(--orange-600, var(--orange-500));
  text-decoration: none;
}
.msource-meeting:hover { text-decoration: underline; }
.msource-meeting--static { color: var(--text-strong); }
.msource-meta { font-size: var(--fs-xs); color: var(--text-muted); }
.msource-quote {
  margin: var(--space-1) 0 0;
  padding-left: var(--space-3);
  border-left: 2px solid var(--orange-500);
  color: var(--text-body);
  font-size: var(--fs-sm);
}

/* One cohesive pill bar — input + button share a surface, matching the
   starter pills' rounded language instead of a bare field next to a block
   button. The bar (not the textarea) carries the focus ring. */
.mchat-composer {
  display: flex;
  gap: var(--space-2);
  align-items: flex-end;
  padding: var(--space-2) var(--space-2) var(--space-2) var(--space-4);
  background: var(--surface-card);
  border: 1.5px solid var(--border-default);
  border-radius: 26px;
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    box-shadow var(--dur-fast) var(--ease-standard);
}
.mchat-composer:focus-within {
  border-color: var(--orange-500);
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
/* The Textarea's root is `.field` — its class attr falls through to the inner
   <textarea> (inheritAttrs: false), so the row-fill must target the wrapper
   (same pattern as the SOP composer). */
.mchat-composer :deep(.field) { flex: 1; min-width: 0; }
/* The bar is the field now — strip the inner textarea's own chrome. Font size
   stays ≥16px (fs-md) so iOS doesn't zoom on focus. */
.mchat-composer :deep(.field-textarea) {
  border: none;
  background: transparent;
  border-radius: 0;
  padding-left: 0;
  padding-right: 0;
}
.mchat-composer :deep(.field-textarea:focus-visible) {
  border: none;
  box-shadow: none;
}
.mchat-composer :deep(.btn) { border-radius: var(--radius-pill); }

/* Full-page mode (/ask): the thread takes all remaining height; the composer
   stays pinned at the bottom of the locked column. */
.mchat--fill { flex: 1; min-height: 0; }
.mchat--fill .mchat-thread { flex: 1; max-height: none; }
</style>
