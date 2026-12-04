<script setup lang="ts">
import { Check } from 'lucide-vue-next'
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import PoweredBy from '../components/ui/PoweredBy.vue'
import { apiGet, apiPost } from '../lib/api'
import { initials, setAppTitle } from '../lib/branding'

interface PublicTask {
  task: string
  org_name: string
  logo: string | null
  deadline: string | null
  due_date: string | null
  status: string
  assigner_name: string | null
  contact_name: string
  completed_at: string | null
}

const route = useRoute()
const token = route.params.token as string
const task = ref<PublicTask | null>(null)
const error = ref<string | null>(null)
const loading = ref(true)
const completing = ref(false)
const justCompleted = ref(false)

onMounted(async () => {
  const res = await apiGet<PublicTask>(`/api/public/task/${token}`)
  if (!res.success || !res.data) {
    error.value = res.error ?? 'This task link is not valid.'
  } else {
    task.value = res.data
    setAppTitle(res.data.org_name)
  }
  loading.value = false
})

async function markDone() {
  if (completing.value) return
  completing.value = true
  const res = await apiPost<{ status: string; already_done: boolean }>(
    `/api/public/task/${token}/complete`,
  )
  completing.value = false
  if (!res.success) {
    error.value = res.error ?? 'Something went wrong — try again.'
    return
  }
  justCompleted.value = true
  if (task.value) task.value = { ...task.value, status: 'done' }
}

function onLogoError() {
  if (task.value) task.value = { ...task.value, logo: null }
}

function formatDue(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  })
}
</script>

<template>
  <main class="taskpage">
    <section class="task-card">
      <img src="/brand/graphics/bg-motif.svg" alt="" class="task-motif" aria-hidden="true" />
      <img
        v-if="task?.logo"
        :src="task.logo"
        alt=""
        class="task-mark"
        @error="onLogoError"
      />
      <span
        v-else-if="task?.org_name"
        class="task-monogram"
        :class="{ 'task-monogram--wide': initials(task.org_name).length > 2 }"
        aria-hidden="true"
        >{{ initials(task.org_name) }}</span
      >

      <template v-if="loading">
        <p class="task-loading">Loading your task…</p>
      </template>

      <template v-else-if="error && !task">
        <h1 class="task-title">Task unavailable</h1>
        <p class="task-error" role="alert">{{ error }}</p>
        <p class="task-hint">
          The link may have expired or the task was reassigned. Check with whoever sent it to you.
        </p>
      </template>

      <template v-else-if="task">
        <p class="label task-eyebrow">Task for {{ task.contact_name || 'you' }}</p>
        <h1 class="task-title">{{ task.task }}</h1>
        <p class="task-sub">
          <template v-if="task.assigner_name">
            Assigned by <strong>{{ task.assigner_name }}</strong> ·
          </template>
          {{ task.org_name }}
        </p>
        <p v-if="task.due_date" class="task-due">Due {{ formatDue(task.due_date) }}</p>
        <p v-else-if="task.deadline" class="task-due">Due: {{ task.deadline }}</p>

        <div v-if="task.status === 'done'" class="task-done" role="status">
          <Check class="task-done-ic" aria-hidden="true" />
          <template v-if="justCompleted">
            Done — thanks! You can close this page.
          </template>
          <template v-else>This task is already marked done.</template>
        </div>
        <button
          v-else
          type="button"
          class="task-done-btn"
          :disabled="completing"
          @click="markDone"
        >
          <Check class="task-btn-ic" aria-hidden="true" />
          {{ completing ? 'Marking…' : 'Mark as done' }}
        </button>
        <p v-if="error" class="task-error" role="alert">{{ error }}</p>

        <PoweredBy tone="dark" class="task-credit" />
      </template>
    </section>
  </main>
</template>

<style scoped>
.taskpage {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: var(--space-4);
  background: var(--surface-app);
}
.task-card {
  position: relative;
  overflow: hidden;
  width: 100%;
  max-width: 420px;
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  padding: var(--space-10);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.task-motif {
  position: absolute;
  right: -20%;
  top: -20%;
  width: 55%;
  opacity: 0.04;
  pointer-events: none;
}
.task-mark {
  position: relative;
  width: auto;
  height: 44px;
  max-width: 200px;
  max-height: 56px;
  object-fit: contain;
  align-self: flex-start;
  margin-bottom: var(--space-2);
}
.task-monogram {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  margin-bottom: var(--space-2);
  border-radius: var(--radius-md);
  background: var(--navy-900);
  color: var(--white);
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-md);
}
.task-monogram--wide { font-size: var(--fs-xs); }
.task-eyebrow { position: relative; letter-spacing: var(--ls-wider); }
.task-title { position: relative; font: var(--text-h3); overflow-wrap: anywhere; }
.task-sub { position: relative; color: var(--text-muted); font: var(--text-body-md); }
.task-due {
  position: relative;
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  color: var(--text-strong);
}
.task-loading { color: var(--text-muted); }
.task-error {
  position: relative;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--red-100);
  color: #a12a1f;
  font: var(--text-body-sm);
}
.task-hint { color: var(--text-muted); font: var(--text-body-sm); }

.task-done-btn {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: 52px;
  margin-top: var(--space-3);
  border: none;
  border-radius: var(--radius-md);
  background: var(--orange-500);
  color: var(--white);
  font-family: var(--font-ui);
  font-size: var(--fs-md);
  font-weight: var(--fw-bold);
  cursor: pointer;
  box-shadow: var(--shadow-accent);
  transition: background var(--dur-fast) var(--ease-standard);
}
.task-done-btn:hover:not(:disabled) { background: var(--orange-600, #c93a10); }
.task-done-btn:disabled { opacity: 0.7; cursor: default; }
.task-btn-ic { width: 20px; height: 20px; }

.task-done {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--green-100, #e6f4ea);
  color: var(--green-700, #1a7f37);
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
}
.task-done-ic { width: 20px; height: 20px; flex-shrink: 0; }
.task-credit { position: relative; margin-top: var(--space-3); }
</style>
