<script setup lang="ts">
import { Download, ExternalLink, FileText, Library, Trash2, Upload } from 'lucide-vue-next'
import { onMounted, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import Badge from '../components/ui/Badge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import { apiDelete, apiGet, apiUpload } from '../lib/api'
import { isBrowserViewable, viewLinkTarget } from '../lib/files'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toasts'

// New tab in a browser; same-window in the installed app (history-preserving —
// a no-history _blank context exits the whole app when closed on iOS/Android).
const viewTarget = viewLinkTarget()

interface DocItem {
  id: string
  title: string
  source_filename: string
  created_at: string
  // Admin listing only
  token_count?: number
  uploaded_by_name?: string | null
}

const ACCEPT = '.docx,.pdf,.txt,.md'
const auth = useAuthStore()
const toasts = useToastStore()
const docs = ref<DocItem[]>([])
const loading = ref(true)
const uploading = ref(false)
const dragging = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)

async function load() {
  // Admins get the richer listing (word counts, uploader); members the
  // read-only library. Both are the same org-scoped SOP set.
  const url = auth.isAdmin ? '/api/admin/docs?doc_type=sop' : '/api/sop/docs'
  const res = await apiGet<DocItem[]>(url)
  docs.value = res.data ?? []
  loading.value = false
}

async function upload(file: File) {
  uploading.value = true
  const form = new FormData()
  form.append('file', file)
  form.append('doc_type', 'sop')
  const res = await apiUpload<DocItem>('/api/admin/docs', form)
  uploading.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Upload failed.')
    return
  }
  toasts.success(`Added “${res.data?.title ?? file.name}”`)
  await load()
}

function onFilePicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) void upload(file)
  input.value = '' // allow re-selecting the same file
}
function onDrop(e: DragEvent) {
  dragging.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) void upload(file)
}

async function remove(doc: DocItem) {
  const res = await apiDelete(`/api/admin/docs/${doc.id}`)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not delete.')
    return
  }
  toasts.info(`Removed “${doc.title}”`)
  await load()
}

function approxSize(tokens: number): string {
  // ~4 chars/token; show a friendly word estimate
  const words = Math.round((tokens * 4) / 6)
  return `~${words.toLocaleString()} words`
}
function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="docs">
      <header class="docs-head">
        <p class="page-eyebrow label">SOP documents</p>
        <p v-if="auth.isAdmin" class="page-sub">
          Upload your Standard Operating Procedures. The SOP Assistant answers staff questions
          from everything here, and every member can read the originals below.
        </p>
        <p v-else class="page-sub">
          Your organization's Standard Operating Procedures. Open or download any document —
          or ask the SOP Assistant and it will answer from these.
        </p>
      </header>

      <AppCard v-if="auth.isAdmin">
        <div
          class="dropzone"
          :class="{ 'dropzone--active': dragging }"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDrop"
        >
          <Upload class="dropzone-icon" aria-hidden="true" />
          <p class="dropzone-title">Drag a file here, or</p>
          <AppButton :loading="uploading" :disabled="uploading" @click="fileInput?.click()">
            Choose a file
          </AppButton>
          <p class="dropzone-hint">PDF, Word (.docx), .txt or .md · up to 15 MB</p>
          <input
            ref="fileInput"
            type="file"
            :accept="ACCEPT"
            class="visually-hidden"
            @change="onFilePicked"
          />
        </div>
      </AppCard>

      <p v-if="loading" class="muted">Loading…</p>
      <EmptyState
        v-else-if="docs.length === 0"
        title="No SOPs yet"
        image="/brand/logos/mark-navy.svg"
        compact
      >
        <template v-if="auth.isAdmin">
          Upload your first SOP above — once it's in, the SOP Assistant can answer questions about it.
        </template>
        <template v-else>
          Your organization hasn't added any SOP documents yet. Ask an admin to upload them.
        </template>
      </EmptyState>

      <AppCard v-else>
        <h2 class="card-title">
          <Library class="title-ic" aria-hidden="true" />
          Library
          <Badge tone="neutral" size="sm">{{ docs.length }}</Badge>
        </h2>
        <ul class="doc-list">
          <li v-for="doc in docs" :key="doc.id" class="doc-row">
            <span class="doc-icon" aria-hidden="true"><FileText /></span>
            <div class="doc-main">
              <span class="doc-title">{{ doc.title }}</span>
              <span class="doc-meta">
                <template v-if="doc.token_count != null">{{ approxSize(doc.token_count) }} · </template>
                {{ formatDate(doc.created_at) }}
                <template v-if="doc.uploaded_by_name"> · {{ doc.uploaded_by_name }}</template>
              </span>
            </div>
            <span class="doc-actions">
              <a
                v-if="isBrowserViewable(doc.source_filename)"
                class="chip"
                :href="`/api/sop/docs/${doc.id}/download?inline=1`"
                :target="viewTarget"
                :rel="viewTarget && 'noopener'"
              >
                <ExternalLink class="chip-ic" aria-hidden="true" /> View
              </a>
              <a
                class="chip chip--icon"
                :href="`/api/sop/docs/${doc.id}/download`"
                download
                aria-label="Download document"
                title="Download"
              >
                <Download class="chip-ic" aria-hidden="true" />
              </a>
              <button
                v-if="auth.isAdmin"
                type="button"
                class="chip chip--icon chip--danger"
                aria-label="Delete document"
                title="Delete"
                @click="remove(doc)"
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
.docs { display: flex; flex-direction: column; gap: var(--space-5); max-width: var(--content-max-width); }
.docs-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 60ch;
}
.muted { color: var(--text-muted); font: var(--text-body-sm); }
.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic { width: 18px; height: 18px; color: var(--navy-700); }
.docs :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-8);
  border: 1.5px dashed var(--border-default);
  border-radius: var(--radius-md);
  background: var(--surface-sunken);
  text-align: center;
  transition: border-color var(--dur-fast) var(--ease-standard), background var(--dur-fast) var(--ease-standard);
}
.dropzone--active { border-color: var(--orange-500); background: var(--orange-050); }
.dropzone-icon { width: 28px; height: 28px; color: var(--text-muted); }
.dropzone-title { font-weight: var(--fw-medium); color: var(--text-strong); }
.dropzone-hint { font: var(--text-caption); color: var(--text-muted); }

.doc-list { list-style: none; padding: 0; display: flex; flex-direction: column; }
.doc-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.doc-row:last-child { border-bottom: none; }
.doc-icon {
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
.doc-icon svg { width: 18px; height: 18px; }
.doc-main { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.doc-title { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); overflow-wrap: anywhere; }
.doc-meta { font: var(--text-body-sm); color: var(--text-muted); }

.doc-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
  flex-wrap: wrap;
  justify-content: flex-end;
}

/* Action chips — the archive-row idiom */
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
.chip:hover {
  border-color: var(--orange-500);
  color: var(--orange-500);
  background: var(--surface-accent-soft);
}
.chip--icon { padding: 6px 8px; }
.chip--danger:hover {
  border-color: var(--red-500);
  color: var(--red-500);
  background: var(--red-100);
}
.chip-ic { width: 14px; height: 14px; }

@media (max-width: 640px) {
  .doc-row { flex-wrap: wrap; }
  .doc-main { flex: 1 1 60%; min-width: 140px; }
  .doc-actions {
    width: 100%;
    justify-content: flex-start;
    padding-left: calc(var(--space-10) + var(--space-3));
  }
}
</style>
