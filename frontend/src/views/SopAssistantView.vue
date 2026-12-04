<script setup lang="ts">
import { Download, ExternalLink, FileText, MessageSquare, Send } from 'lucide-vue-next'
import { nextTick, reactive, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppButton from '../components/ui/AppButton.vue'
import Textarea from '../components/ui/Textarea.vue'
import { isBrowserViewable, viewLinkTarget } from '../lib/files'
import { renderMarkdown } from '../lib/markdown'
import { apiPostStream } from '../lib/api'

interface Source {
  document_id: string
  title: string
  source_filename: string
  section: string
  quote: string
}

interface Turn {
  role: 'user' | 'assistant'
  text: string
  sources?: Source[]
  error?: boolean
  /** Streaming in: text is growing; the thinking label shows while empty. */
  streaming?: boolean
}

// A curated pool of starters grounded in the uploaded SOPs. We show a random 3
// each visit so the welcome screen feels fresh and points at different docs.
const EXAMPLE_POOL = [
  "What's the change order approval process, and who gives final approval?",
  'When is a Safety Minute required?',
  'Who creates the construction schedule, and what software do they use?',
  'Walk me through the submittal review and approval process.',
  'When does the subcontract process begin?',
  "I'm a new PM starting a project next week — what do I need to set up?",
  'What are the main categories of project closeout?',
  "What happens on a new hire's first day?",
  'Who approves invoices and manages job costs?',
  'What should a weekly report include?',
  'When does preconstruction begin, and how do we decide GC vs. Design-Build?',
  'What is the Superintendent responsible for across our processes?',
]

// Pick 3 distinct starters at random for this visit (setup runs on each mount).
const examples = [...EXAMPLE_POOL].sort(() => Math.random() - 0.5).slice(0, 3)

// New tab in a browser; same-window in the installed app (history-preserving —
// a no-history _blank context exits the whole app when closed on iOS/Android).
const viewTarget = viewLinkTarget()

const question = ref('')
const asking = ref(false)
const thread = ref<Turn[]>([])
const threadEl = ref<HTMLElement | null>(null)

// Enter sends; Shift+Enter inserts a newline. The Textarea primitive owns
// auto-grow (and shrinks itself when `question` is cleared).
function onComposerKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    void ask()
  }
}

async function scrollToBottom() {
  await nextTick()
  threadEl.value?.scrollTo({ top: threadEl.value.scrollHeight, behavior: 'smooth' })
}

// Cited sources link straight to the original file (in-app Markdown viewer was
// reverted 2026-08-03 — OCR'd docs read badly as extracted text; the visual
// original is the better artifact). "View" = inline in a new tab, for formats
// a browser can render; everything gets "Download".

/** Align a turn's TOP with the top of the thread — long answers read from the
 * start instead of landing the user at the bottom. */
async function scrollToTurnTop(index: number) {
  await nextTick()
  const container = threadEl.value
  const turn = container?.querySelectorAll<HTMLElement>('.turn')[index]
  if (!container || !turn) return
  const delta = turn.getBoundingClientRect().top - container.getBoundingClientRect().top
  container.scrollTo({ top: container.scrollTop + delta - 8, behavior: 'smooth' })
}

async function ask(text?: string) {
  const q = (text ?? question.value).trim()
  if (!q || asking.value) return
  question.value = ''
  thread.value.push({ role: 'user', text: q })
  asking.value = true

  // The assistant turn exists from the start — its text streams in.
  // MUST be reactive() — mutations on a raw pushed object bypass Vue tracking
  // (deltas would render only in one batch at the end).
  const turn = reactive<Turn>({ role: 'assistant', text: '', streaming: true })
  thread.value.push(turn)
  const turnIndex = thread.value.length - 1
  await scrollToBottom()
  // Anchor the top of the incoming answer once so it reads from the start.
  await scrollToTurnTop(turnIndex)

  await apiPostStream<{ answer: string; sources: Source[] }>(
    '/api/sop/ask/stream',
    { question: q },
    {
      onDelta: (delta) => {
        turn.text += delta
      },
      onDone: (data) => {
        // The done payload is authoritative — replace the accumulated text.
        turn.text = data.answer
        turn.sources = data.sources
        turn.streaming = false
      },
      onError: (message) => {
        turn.text = message || 'Something went wrong answering that.'
        turn.error = true
        turn.streaming = false
      },
    },
  )
  asking.value = false
}
</script>

<template>
  <AppLayout>
    <div class="sop">
      <div ref="threadEl" class="thread">
        <!-- Welcome / empty state -->
        <div v-if="thread.length === 0" class="welcome">
          <span class="welcome-icon" aria-hidden="true"><MessageSquare /></span>
          <p class="muted">Try one of these to get started:</p>
          <div class="examples">
            <button v-for="ex in examples" :key="ex" class="example" @click="ask(ex)">{{ ex }}</button>
          </div>
        </div>

        <div
          v-for="(turn, i) in thread"
          :key="i"
          class="turn"
          :class="`turn--${turn.role}`"
        >
          <div v-if="turn.role === 'user'" class="bubble bubble--user">{{ turn.text }}</div>
          <div
            v-else
            class="bubble bubble--assistant"
            :class="{ 'bubble--error': turn.error }"
          >
            <!-- Model markdown, sanitized in renderMarkdown -->
            <p v-if="turn.streaming && !turn.text" class="thinking">Thinking…</p>
            <div
              v-else
              class="prose"
              :class="{ 'prose--streaming': turn.streaming }"
              v-html="renderMarkdown(turn.text)"
            />

            <div v-if="turn.sources && turn.sources.length" class="sources">
              <p class="sources-label">Sources</p>
              <ul class="source-list">
                <li v-for="(src, si) in turn.sources" :key="si" class="source">
                  <div class="source-head">
                    <span class="source-file">
                      <FileText class="source-icon" aria-hidden="true" />
                      {{ src.title }}
                    </span>
                    <span v-if="src.section" class="source-section">{{ src.section }}</span>
                    <span class="source-links">
                      <a
                        v-if="isBrowserViewable(src.source_filename)"
                        class="source-link"
                        :href="`/api/sop/docs/${src.document_id}/download?inline=1`"
                        :target="viewTarget"
                        :rel="viewTarget && 'noopener'"
                      >
                        <ExternalLink class="source-icon" aria-hidden="true" /> View
                      </a>
                      <a
                        class="source-link"
                        :href="`/api/sop/docs/${src.document_id}/download`"
                        download
                      >
                        <Download class="source-icon" aria-hidden="true" /> Download
                      </a>
                    </span>
                  </div>
                  <blockquote v-if="src.quote" class="source-quote">{{ src.quote }}</blockquote>
                </li>
              </ul>
            </div>
          </div>
        </div>

      </div>

      <form class="composer" @submit.prevent="ask()">
        <Textarea
          v-model="question"
          class="composer-field"
          auto-grow
          :max-height="200"
          :rows="1"
          placeholder="Ask a question about your SOPs…"
          aria-label="Ask the SOP assistant"
          :disabled="asking"
          @keydown="onComposerKeydown"
        />
        <AppButton type="submit" :loading="asking" :disabled="asking || !question.trim()">
          <template #icon><Send /></template>
          Ask
        </AppButton>
      </form>
    </div>
  </AppLayout>
</template>

<style scoped>
.sop {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  max-width: var(--readable-max-width);
  /* Fill the content area so the composer is always on-screen; thread scrolls.
     Desktop has no bottom nav; the content gutter is applied top + bottom. */
  height: calc(100dvh - var(--topbar-height) - 2 * var(--gutter-page));
}
.muted { color: var(--text-muted); font: var(--text-body-sm); }

.thread {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  padding: var(--space-2);
}

.welcome {
  margin: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-3);
  text-align: center;
  padding: var(--space-8) var(--space-4);
}
.welcome-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-12);
  height: var(--space-12);
  border-radius: var(--radius-pill);
  background: var(--orange-050);
  color: var(--orange-500);
}
.welcome-icon svg { width: 24px; height: 24px; }
.examples { display: flex; flex-direction: column; gap: var(--space-2); margin-top: var(--space-2); }
.example {
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--surface-card);
  color: var(--text-body);
  font: var(--text-body-sm);
  text-align: left;
  cursor: pointer;
  transition: border-color var(--dur-fast) var(--ease-standard);
}
.example:hover { border-color: var(--orange-500); }

.turn { display: flex; }
.turn--user { justify-content: flex-end; }
.turn--assistant { justify-content: flex-start; }
.bubble {
  max-width: 85%;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-lg);
  font: var(--text-body-md);
  line-height: var(--lh-normal);
}
.bubble--user { background: var(--navy-900); color: var(--text-on-navy); border-bottom-right-radius: var(--radius-xs); }
.bubble--assistant {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-xs);
  color: var(--text-body);
  border-bottom-left-radius: var(--radius-xs);
}
.bubble--error { background: var(--red-100); border-color: var(--red-100); color: #a12a1f; }
.thinking {
  color: var(--text-muted);
  margin: 0;
  animation: sop-pulse 1.4s ease-in-out infinite;
}
@keyframes sop-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.45; }
}
/* Blinking caret while the answer streams in */
.prose--streaming::after {
  content: '▍';
  color: var(--orange-500);
  animation: sop-blink 1s steps(2) infinite;
}
@keyframes sop-blink {
  50% { opacity: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .thinking, .prose--streaming::after { animation: none; }
}

/* One cohesive pill bar — input + button share a surface (matches the /ask
   chat + the starter pills). The bar, not the textarea, carries the ring. */
.composer {
  display: flex;
  align-items: flex-end; /* keep the send button pinned to the bottom as the box grows */
  gap: var(--space-2);
  margin-top: var(--space-2);
  padding: var(--space-2) var(--space-2) var(--space-2) var(--space-4);
  background: var(--surface-card);
  border: 1.5px solid var(--border-default);
  border-radius: 26px;
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    box-shadow var(--dur-fast) var(--ease-standard);
}
.composer:focus-within {
  border-color: var(--orange-500);
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
/* The Textarea primitive fills the composer row; its own chrome is stripped —
   the bar is the field. Font stays ≥16px (fs-md) so iOS doesn't zoom. */
.composer :deep(.field) {
  flex: 1;
  min-width: 0;
}
.composer :deep(.field-textarea) {
  border: none;
  background: transparent;
  border-radius: 0;
  padding-left: 0;
  padding-right: 0;
}
.composer :deep(.field-textarea:focus-visible) {
  border: none;
  box-shadow: none;
}
.composer :deep(.btn) { border-radius: var(--radius-pill); }

/* Markdown answer styling */
.prose :deep(p) { margin: 0 0 var(--space-2); }
.prose :deep(p:last-child) { margin-bottom: 0; }
.prose :deep(ul),
.prose :deep(ol) { margin: 0 0 var(--space-2); padding-left: var(--space-5); display: flex; flex-direction: column; gap: 4px; }
.prose :deep(strong) { color: var(--text-strong); font-weight: var(--fw-semibold); }
.prose :deep(h1),
.prose :deep(h2),
.prose :deep(h3) { font-size: var(--fs-md); margin: var(--space-2) 0 var(--space-1); }
.prose :deep(code) { font-family: var(--font-mono); font-size: var(--fs-sm); background: var(--surface-sunken); padding: 1px 4px; border-radius: var(--radius-xs); }

/* Cited sources */
.sources {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
.sources-label {
  font: var(--text-body-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  margin: 0 0 var(--space-2);
}
.source-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
.source {
  padding: var(--space-2) var(--space-3);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.source-head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-2); }
.source-file {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 24px;
  color: var(--text-strong);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
}
.source-icon { width: 14px; height: 14px; }
.source-section { color: var(--text-muted); font-size: var(--fs-sm); }
.source-links { display: inline-flex; gap: var(--space-3); margin-left: auto; }
.source-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--orange-600, var(--orange-500));
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  text-decoration: none;
}
.source-link:hover { text-decoration: underline; }
.source-quote {
  margin: var(--space-1) 0 0;
  padding-left: var(--space-3);
  border-left: 2px solid var(--orange-500);
  color: var(--text-body);
  font-size: var(--fs-sm);
  font-style: italic;
}

/* Mobile: also subtract the sticky bottom nav (+ safe area) and the smaller
   content padding, so the composer stays above the fold. */
@media (max-width: 1023px) {
  .sop {
    height: calc(
      100dvh - var(--topbar-height) - var(--bottomnav-height) -
        env(safe-area-inset-bottom) - 2 * var(--space-4)
    );
  }
}
</style>
