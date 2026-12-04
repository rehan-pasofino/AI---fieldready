<script setup lang="ts">
import {
  ArrowRight,
  Check,
  Download,
  FilePenLine,
  FileText,
  History,
  Library,
  RotateCcw,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import Badge from '../components/ui/Badge.vue'
import Textarea from '../components/ui/Textarea.vue'
import { renderMarkdown } from '../lib/markdown'
import {
  deleteSop,
  docxUrl,
  extractTranscript,
  listHistory,
  publishSop,
  streamGenerate,
  TRANSCRIPT_PREFIX,
} from '../lib/sopGenerator'
import type { SopGenMessage, SopGenRecord } from '../lib/sopGenerator'
import { useToastStore } from '../stores/toasts'

const toasts = useToastStore()

const transcript = ref('')
const fileName = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const extracting = ref(false)

const busy = ref(false)
const streamText = ref('')
const errorMsg = ref<string | null>(null)

const result = ref<{ sopMd: string; record: SopGenRecord } | null>(null)
const clarify = ref<{ message: string; options: string[] } | null>(null)
const followUp = ref('')

// The whole conversation lives client-side and is resent each call (the
// backend is stateless) — same design as the source app.
let conversation: SopGenMessage[] = []
// Multi-process flow: when Claude offers a list of processes, keep the
// remaining ones so "Generate Next Process" continues the same thread
// without re-uploading the transcript.
const processQueue = ref<string[]>([])
let multiHistory: SopGenMessage[] | null = null

const history = ref<SopGenRecord[]>([])

// A clarification is a "process picker" only when Claude explicitly asks
// which process to document — confirmation prompts are not.
function isProcessPicker(text: string): boolean {
  return /which\s+(process|workflow|sop|procedure)/i.test(text)
}
const clarifyHeader = computed(() =>
  clarify.value && isProcessPicker(clarify.value.message)
    ? 'Which process should we document first?'
    : 'More information is needed',
)

const streamHtml = computed(() => renderMarkdown(streamText.value))
const resultHtml = computed(() => (result.value ? renderMarkdown(result.value.sopMd) : ''))

async function loadHistory() {
  const res = await listHistory()
  history.value = res.data ?? []
}
onMounted(loadHistory)

async function runStream(convo: SopGenMessage[]) {
  busy.value = true
  errorMsg.value = null
  streamText.value = ''
  await streamGenerate(transcript.value, convo, {
    onDelta: (text) => {
      streamText.value += text
    },
    onDone: (done) => {
      if (done.kind === 'sop') {
        result.value = { sopMd: done.sop_md, record: done.record }
        clarify.value = null
        // Keep the thread (with the SOP as an assistant turn) so "Generate
        // Next Process" continues it instead of starting over.
        multiHistory =
          processQueue.value.length > 0
            ? [...convo, { role: 'assistant', content: done.sop_md }]
            : null
        conversation = []
        void loadHistory()
        toasts.success('SOP generated')
      } else {
        clarify.value = { message: done.message, options: done.options }
        conversation = [...convo, { role: 'assistant', content: done.message }]
        if (done.options.length > 0 && processQueue.value.length === 0) {
          processQueue.value = [...done.options]
        }
      }
    },
    onError: (message) => {
      errorMsg.value = message
    },
  })
  busy.value = false
  streamText.value = ''
}

async function generate() {
  if (!transcript.value.trim() || busy.value) return
  result.value = null
  clarify.value = null
  processQueue.value = []
  multiHistory = null
  const initial: SopGenMessage[] = [
    { role: 'user', content: `${TRANSCRIPT_PREFIX}${transcript.value}` },
  ]
  conversation = initial
  await runStream(initial)
}

async function answerClarify(answer: string) {
  const text = answer.trim()
  if (!text || busy.value) return
  followUp.value = ''
  const next: SopGenMessage[] = [...conversation, { role: 'user', content: text }]
  conversation = next
  clarify.value = null
  // If they picked one of the offered processes, take it off the queue.
  processQueue.value = processQueue.value.filter(
    (p) => p.toLowerCase() !== text.toLowerCase(),
  )
  await runStream(next)
}

async function generateNextProcess() {
  if (busy.value || processQueue.value.length === 0 || !multiHistory) return
  const nextProcess = processQueue.value[0]
  processQueue.value = processQueue.value.slice(1)
  result.value = null
  const next: SopGenMessage[] = [
    ...multiHistory,
    {
      role: 'user',
      content: `Please now generate the SOP for the next process: "${nextProcess}". Use the same transcript already provided.`,
    },
  ]
  conversation = next
  await runStream(next)
}

function resetAll() {
  transcript.value = ''
  fileName.value = ''
  result.value = null
  clarify.value = null
  errorMsg.value = null
  followUp.value = ''
  processQueue.value = []
  multiHistory = null
  conversation = []
  if (fileInput.value) fileInput.value.value = ''
}

async function onFilePicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  extracting.value = true
  const res = await extractTranscript(file)
  extracting.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not read that file.')
    return
  }
  transcript.value = res.data.text
  fileName.value = file.name
}

const publishing = ref(false)
async function publish(record: SopGenRecord) {
  publishing.value = true
  const res = await publishSop(record.id)
  publishing.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not publish that SOP.')
    return
  }
  record.published_doc_id = res.data.document_id
  toasts.success(
    res.data.already_published
      ? 'Already in the SOP library'
      : 'Added to the SOP library — the SOP Assistant can answer from it now',
  )
  void loadHistory()
}

async function removeRecord(record: SopGenRecord) {
  const res = await deleteSop(record.id)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not delete.')
    return
  }
  if (result.value?.record.id === record.id) result.value = null
  toasts.info(`Removed “${record.title}”`)
  await loadHistory()
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}
</script>

<template>
  <AppLayout>
    <div class="sopgen">
      <header class="sopgen-head">
        <p class="page-eyebrow label">SOP Generator</p>
        <p class="page-sub">
          Paste a discovery-call transcript and generate a formatted SOP Word document.
          Review it, download it, or add it straight to your SOP library.
        </p>
      </header>

      <!-- Input -->
      <AppCard v-if="!result && !clarify && !busy">
        <h2 class="card-title"><FilePenLine class="title-ic" aria-hidden="true" /> New SOP</h2>
        <Textarea
          v-model="transcript"
          :rows="10"
          placeholder="Paste the meeting transcript here…"
          aria-label="Meeting transcript"
          class="transcript-box"
        />
        <div class="input-actions">
          <AppButton
            variant="outline"
            :loading="extracting"
            :disabled="extracting || busy"
            @click="fileInput?.click()"
          >
            <template #icon><Upload /></template>
            Upload .txt / .docx
          </AppButton>
          <span v-if="fileName" class="file-name">{{ fileName }}</span>
          <span class="spacer" />
          <AppButton :disabled="!transcript.trim() || busy" @click="generate">
            <template #icon><FileText /></template>
            Generate SOP
          </AppButton>
        </div>
        <input
          ref="fileInput"
          type="file"
          accept=".txt,.docx"
          class="visually-hidden"
          @change="onFilePicked"
        />
      </AppCard>

      <div v-if="errorMsg" class="banner-error" role="alert">{{ errorMsg }}</div>

      <!-- Live stream preview -->
      <AppCard v-if="busy">
        <h2 class="card-title">
          <FileText class="title-ic" aria-hidden="true" />
          Writing…
          <Badge tone="neutral" size="sm">live</Badge>
        </h2>
        <p v-if="!streamText" class="muted">Reading the transcript…</p>
        <!-- eslint-disable-next-line vue/no-v-html — sanitized in renderMarkdown -->
        <div v-else class="sop-md sop-md--streaming" v-html="streamHtml" />
      </AppCard>

      <!-- Clarify -->
      <AppCard v-if="clarify && !busy" class="clarify-card">
        <h2 class="card-title">{{ clarifyHeader }}</h2>
        <!-- eslint-disable-next-line vue/no-v-html — sanitized in renderMarkdown -->
        <div class="sop-md clarify-msg" v-html="renderMarkdown(clarify.message)" />
        <div v-if="clarify.options.length" class="clarify-options">
          <AppButton
            v-for="option in clarify.options"
            :key="option"
            variant="outline"
            size="sm"
            :disabled="busy"
            @click="answerClarify(option)"
          >
            {{ option }}
          </AppButton>
        </div>
        <form class="clarify-form" @submit.prevent="answerClarify(followUp)">
          <Textarea
            v-model="followUp"
            :rows="1"
            placeholder="Or answer in your own words…"
            aria-label="Clarification answer"
            @keydown.enter.exact.prevent="answerClarify(followUp)"
          />
          <AppButton type="submit" size="sm" :disabled="!followUp.trim() || busy">
            <template #icon><ArrowRight /></template>
            Send
          </AppButton>
        </form>
      </AppCard>

      <!-- Result -->
      <AppCard v-if="result && !busy">
        <h2 class="card-title">
          <Check class="title-ic title-ic--ok" aria-hidden="true" />
          {{ result.record.title }}
        </h2>
        <div class="result-actions">
          <a class="chip" :href="docxUrl(result.record.id)" download>
            <Download class="chip-ic" aria-hidden="true" /> Download Word doc
          </a>
          <button
            type="button"
            class="chip"
            :disabled="publishing || !!result.record.published_doc_id"
            @click="publish(result.record)"
          >
            <Library class="chip-ic" aria-hidden="true" />
            {{ result.record.published_doc_id ? 'In SOP library' : 'Add to SOP library' }}
          </button>
          <AppButton
            v-if="processQueue.length"
            size="sm"
            :disabled="busy"
            @click="generateNextProcess"
          >
            <template #icon><ArrowRight /></template>
            Generate next process ({{ processQueue.length }} left)
          </AppButton>
          <AppButton variant="outline" size="sm" @click="resetAll">
            <template #icon><RotateCcw /></template>
            New SOP
          </AppButton>
        </div>
        <!-- eslint-disable-next-line vue/no-v-html — sanitized in renderMarkdown -->
        <div class="sop-md" v-html="resultHtml" />
      </AppCard>

      <!-- History -->
      <AppCard v-if="history.length">
        <h2 class="card-title">
          <History class="title-ic" aria-hidden="true" />
          Generated SOPs
          <Badge tone="neutral" size="sm">{{ history.length }}</Badge>
        </h2>
        <ul class="gen-list">
          <li v-for="record in history" :key="record.id" class="gen-row">
            <span class="gen-icon" aria-hidden="true"><FileText /></span>
            <div class="gen-main">
              <span class="gen-title">{{ record.title }}</span>
              <span class="gen-meta">
                {{ formatDate(record.created_at) }}
                <Badge v-if="record.published_doc_id" tone="success" size="sm">In library</Badge>
              </span>
            </div>
            <span class="gen-actions">
              <a class="chip chip--icon" :href="docxUrl(record.id)" download aria-label="Download Word doc" title="Download">
                <Download class="chip-ic" aria-hidden="true" />
              </a>
              <button
                v-if="!record.published_doc_id"
                type="button"
                class="chip"
                :disabled="publishing"
                @click="publish(record)"
              >
                <Library class="chip-ic" aria-hidden="true" /> Add to library
              </button>
              <button
                type="button"
                class="chip chip--icon chip--danger"
                aria-label="Delete generated SOP"
                title="Delete"
                @click="removeRecord(record)"
              >
                <Trash2 class="chip-ic" aria-hidden="true" />
              </button>
            </span>
          </li>
        </ul>
      </AppCard>
    </div>
  </AppLayout>
</template>

<style scoped>
.sopgen { display: flex; flex-direction: column; gap: var(--space-5); max-width: var(--content-max-width); }
.sopgen-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub { font: var(--text-body); color: var(--text-muted); max-width: 60ch; }
.muted { color: var(--text-muted); font: var(--text-body-sm); }
.sopgen :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic { width: 18px; height: 18px; color: var(--navy-700); flex-shrink: 0; }
.title-ic--ok { color: var(--green-600, #1a7f37); }

.transcript-box :deep(textarea) { min-height: 220px; }
.input-actions { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.file-name { font: var(--text-body-sm); color: var(--text-muted); overflow-wrap: anywhere; }
.spacer { flex: 1; }

/* Rendered SOP markdown */
.sop-md { font: var(--text-body); color: var(--text-strong); overflow-wrap: anywhere; }
.sop-md :deep(h1) { font-size: var(--fs-xl); margin: var(--space-4) 0 var(--space-2); }
.sop-md :deep(h2) { font-size: var(--fs-lg); margin: var(--space-4) 0 var(--space-2); }
.sop-md :deep(h3) { font-size: var(--fs-md); margin: var(--space-3) 0 var(--space-2); }
.sop-md :deep(p) { margin: 0 0 var(--space-2); }
.sop-md :deep(ul), .sop-md :deep(ol) { padding-left: var(--space-5); margin: 0 0 var(--space-2); }
.sop-md--streaming { opacity: 0.85; }

.clarify-card { border-left: 3px solid var(--orange-500); }
.clarify-msg { color: var(--text-strong); }
.clarify-options { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.clarify-form { display: flex; gap: var(--space-2); align-items: flex-end; }
.clarify-form > :first-child { flex: 1; }

.result-actions { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }

.gen-list { list-style: none; padding: 0; display: flex; flex-direction: column; }
.gen-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.gen-row:last-child { border-bottom: none; }
.gen-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-10);
  height: var(--space-10);
  border-radius: var(--radius-md);
  background: var(--orange-050);
  color: var(--orange-500);
  flex-shrink: 0;
}
.gen-icon svg { width: 18px; height: 18px; }
.gen-main { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.gen-title { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); overflow-wrap: anywhere; }
.gen-meta { font: var(--text-body-sm); color: var(--text-muted); display: inline-flex; align-items: center; gap: var(--space-2); }
.gen-actions { display: inline-flex; align-items: center; gap: var(--space-2); flex-shrink: 0; flex-wrap: wrap; justify-content: flex-end; }

/* Action chips — the file-row idiom (DocumentsView) */
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  min-height: 32px;
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--surface-card);
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  cursor: pointer;
  text-decoration: none;
  white-space: nowrap;
  transition: border-color var(--dur-fast) var(--ease-standard),
    color var(--dur-fast) var(--ease-standard),
    background var(--dur-fast) var(--ease-standard);
}
.chip:hover:not(:disabled) {
  border-color: var(--orange-500);
  color: var(--orange-500);
  background: var(--surface-accent-soft);
}
.chip:disabled { opacity: 0.6; cursor: default; }
.chip--icon { padding: 6px 8px; }
.chip--danger:hover {
  border-color: var(--red-500);
  color: var(--red-500);
  background: var(--red-100);
}
.chip-ic { width: 14px; height: 14px; }

@media (max-width: 640px) {
  .gen-row { flex-wrap: wrap; }
  .gen-main { flex: 1 1 60%; min-width: 140px; }
  .gen-actions { width: 100%; justify-content: flex-start; padding-left: calc(var(--space-10) + var(--space-3)); }
  .clarify-form { flex-direction: column; align-items: stretch; }
}
</style>
