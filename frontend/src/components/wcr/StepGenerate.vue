<script setup lang="ts">
import { Eye, FileCheck, FileText, Loader2, Mail, Paperclip, Sparkles } from 'lucide-vue-next'
import { inject, ref, watchEffect } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import Badge from '../ui/Badge.vue'
import { WCR_WIZARD } from './wcrReport'
import { wcrApi, type WcrGenerateResult } from '../../lib/wcr'
import { viewLinkTarget } from '../../lib/files'
import { useToastStore } from '../../stores/toasts'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard
const toasts = useToastStore()

const generating = ref<'' | 'v1' | 'v2'>('')
const result = ref<WcrGenerateResult | null>(null)
const errorMsg = ref('')

// A week that was already generated restores its final state (PDF links +
// email draft) on revisit — navigating away must never demand a re-generate.
// watchEffect: the report loads async after mount.
watchEffect(() => {
  const report = state.report
  if (result.value || !report?.generated) return
  result.value = {
    ...report.generated,
    renderer: report.pdf_files?.v1 ? 'v1' : 'v2',
  }
})

async function generate(renderer: 'v1' | 'v2') {
  if (!state.report) return
  generating.value = renderer
  errorMsg.value = ''
  const res = await wcrApi.generate(state.report.id, renderer)
  generating.value = ''
  if (res.success && res.data) {
    result.value = res.data
    await wizard.refreshReport()
    toasts.success(`${res.data.filename} generated`)
  } else {
    errorMsg.value = res.error ?? 'Generation failed'
    if (errorMsg.value.includes('gate')) {
      await wizard.refreshGate()
      wizard.go(4)
    }
  }
}

function mailtoHref(r: WcrGenerateResult): string {
  const body = 'Team,\n\nPlease see the weekly client report attached.\n\n—'
  const params = new URLSearchParams({ subject: r.email.subject, body })
  if (r.email.cc.length) params.set('cc', r.email.cc.join(','))
  // URLSearchParams encodes spaces as '+', which mail clients render literally
  return `mailto:${encodeURIComponent(r.email.to.join(','))}?${params.toString().replace(/\+/g, '%20')}`
}
</script>

<template>
  <div>
    <AppCard>
      <h2 class="card-title">
        <FileCheck class="title-ic" aria-hidden="true" />
        Generate the PDF
        <Badge tone="info" size="sm">Rendered from data — not edited by anyone</Badge>
      </h2>
      <p class="card-sub">
        Two formats, same data. <b>Classic</b> is pixel-matched to the workbook PDF
        clients already know; <b>Redesigned</b> is the KPI-led rethink. Generate either
        — or both and compare.
      </p>

      <!-- After a successful generate, "Open the PDF" becomes the one orange
           moment — these demote to ghost so re-generating stays available -->
      <div class="gen-row">
        <AppButton :variant="result ? 'ghost' : 'primary'" :disabled="!!generating" @click="generate('v1')">
          <Loader2 v-if="generating === 'v1'" class="btn-ic spin" aria-hidden="true" />
          <FileText v-else class="btn-ic" aria-hidden="true" />
          {{ result?.renderer === 'v1' ? 'Re-generate — Classic' : 'Generate — Classic format' }}
        </AppButton>
        <AppButton variant="ghost" :disabled="!!generating" @click="generate('v2')">
          <Loader2 v-if="generating === 'v2'" class="btn-ic spin" aria-hidden="true" />
          <Sparkles v-else class="btn-ic" aria-hidden="true" />
          {{ result?.renderer === 'v2' ? 'Re-generate — Redesigned' : 'Generate — Redesigned' }}
        </AppButton>
      </div>

      <p v-if="errorMsg" class="gen-error" role="alert">{{ errorMsg }}</p>

      <template v-if="result">
        <div class="okbox">
          <p class="ok-title">✓ Report generated &amp; filed</p>
          <p class="ok-file">
            {{ result.filename }}
            <template v-if="result.bytes"> · {{ (result.bytes / 1024).toFixed(0) }} KB</template>
            · {{ result.renderer === 'v1' ? 'classic format' : 'redesigned format' }}
          </p>
        </div>

        <div class="email">
          <div class="email-head">
            <span class="k">To</span><span>{{ result.email.to.join(', ') || '— no client emails on the project yet' }}</span>
            <span class="k">Cc</span><span>{{ result.email.cc.join(', ') || '—' }}</span>
            <span class="k">Subject</span><span>{{ result.email.subject }}</span>
            <span class="k">Attach</span><span>{{ result.filename }}</span>
          </div>
          Team,<br /><br />Please see the weekly client report attached.<br /><br />—
        </div>

        <div class="gen-row">
          <a
            class="pdf-link"
            :href="wcrApi.pdfUrl(state.report!.id, result.renderer)"
            :target="viewLinkTarget()"
            rel="noopener"
          >
            <AppButton><Eye class="btn-ic" aria-hidden="true" />Open the PDF</AppButton>
          </a>
          <a class="pdf-link" :href="mailtoHref(result)">
            <AppButton variant="ghost"><Mail class="btn-ic" aria-hidden="true" />Open email draft</AppButton>
          </a>
          <a class="pdf-link" :href="wcrApi.emlUrl(state.report!.id)">
            <AppButton variant="ghost"><Paperclip class="btn-ic" aria-hidden="true" />Download Outlook draft</AppButton>
          </a>
        </div>
        <p class="send-note">
          <b>Open email draft</b> composes in your mail app — your signature is added
          automatically, attach the downloaded PDF by hand. <b>Download Outlook draft</b>
          is an .eml with the Redesigned PDF already attached — classic Outlook opens it
          ready to send, but no signature is auto-inserted.
        </p>
      </template>
    </AppCard>
  </div>
</template>

<style scoped>
.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic {
  width: 18px;
  height: 18px;
  color: var(--navy-700);
}
.card-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-2);
  line-height: 1.55;
}
.gen-row {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
  align-items: center;
  margin-top: var(--space-4);
}
.btn-ic {
  width: 16px;
  height: 16px;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}
.gen-error {
  margin-top: var(--space-3);
  font: var(--text-caption);
  color: var(--red-500);
}
.okbox {
  background: var(--green-100);
  border: 1.5px solid #b5dfc8;
  border-radius: var(--radius-lg);
  padding: var(--space-4) var(--space-5);
  margin-top: var(--space-4);
}
.ok-title {
  font-family: var(--font-ui);
  font-weight: var(--fw-bold);
  color: var(--green-500);
}
.ok-file {
  font: var(--text-caption);
  color: var(--navy-700);
  margin-top: var(--space-2);
  word-break: break-all;
}
.email {
  background: var(--surface-app);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: var(--space-4) var(--space-5);
  font: var(--text-body);
  line-height: 1.6;
  margin-top: var(--space-3);
}
.email-head {
  display: grid;
  grid-template-columns: 72px 1fr;
  gap: 4px var(--space-3);
  font: var(--text-caption);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  margin-bottom: var(--space-3);
}
.email-head .k {
  color: var(--text-muted);
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
}
.pdf-link {
  text-decoration: none;
}
.send-note {
  font: var(--text-caption);
  color: var(--text-muted);
}
</style>
