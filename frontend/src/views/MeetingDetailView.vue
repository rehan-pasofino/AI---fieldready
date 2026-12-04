<script setup lang="ts">
import { ArrowLeft, Check, ExternalLink, Pencil, Plus, RotateCcw, Trash2, TriangleAlert, X } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppLayout from '../components/layout/AppLayout.vue'
import Badge from '../components/ui/Badge.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import AppInput from '../components/ui/AppInput.vue'
import AppSelect from '../components/ui/AppSelect.vue'
import Dialog from '../components/ui/Dialog.vue'
import MeetingChatDock from '../components/meetings/MeetingChatDock.vue'
import IconButton from '../components/ui/IconButton.vue'
import Tabs from '../components/ui/Tabs.vue'
import Tooltip from '../components/ui/Tooltip.vue'
import type { TabItem } from '../components/ui/Tabs.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Skeleton from '../components/ui/Skeleton.vue'
import StatusPill from '../components/ui/StatusPill.vue'
import type { ActionStatus } from '../components/ui/StatusPill.vue'
import UserAvatar from '../components/ui/UserAvatar.vue'
import { apiDelete, apiGet, apiPatch, apiPost } from '../lib/api'
import { renderMarkdown } from '../lib/markdown'
import { useAuthStore } from '../stores/auth'
import { useTasksStore } from '../stores/tasks'
import { useToastStore } from '../stores/toasts'
import { useUiStore } from '../stores/ui'

interface ActionItem {
  id: string
  task: string
  owner: string
  deadline: string
  status: ActionStatus
  assignees: { id: string; name: string }[]
  external_assignees: { id: string; name: string; completed_at: string | null }[]
  completed_at: string | null
  due_date: string | null
  suggested_assignee_id: string | null
  suggested_assignee_name: string | null
}

interface ExternalContact {
  id: string
  name: string
  email: string | null
}
interface MeetingDetail {
  id: string
  title: string
  date: string
  duration: string
  participants: string
  summary: string | null
  key_decisions: string[]
  is_owner: boolean
  action_items: ActionItem[]
  meeting_date: string | null
  provider: string
  source_url: string | null
  host: string | null
}
interface Member {
  id: string
  name: string
  email: string
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const tasks = useTasksStore()
const toasts = useToastStore()
const ui = useUiStore()
const meeting = ref<MeetingDetail | null>(null)
const members = ref<Member[]>([])
const loading = ref(true)
const notFound = ref(false)
const reprocessing = ref(false)
const confirmDelete = ref(false)
const deleting = ref(false)

// Rename (owner or admin) — provider titles are often junk
const renameOpen = ref(false)
const renameSaving = ref(false)
const renameTitle = ref('')

function openRename() {
  if (!meeting.value) return
  renameTitle.value = meeting.value.title
  renameOpen.value = true
}

async function saveRename() {
  const title = renameTitle.value.trim()
  if (!meeting.value || !title) return
  renameSaving.value = true
  const res = await apiPatch<{ title: string }>(
    `/api/meetings/${meeting.value.id}`, { title },
  )
  renameSaving.value = false
  if (res.success && res.data) {
    meeting.value.title = res.data.title
    ui.setTitle(res.data.title) // the topbar shows the meeting name
    renameOpen.value = false
    toasts.success('Meeting renamed')
  } else {
    toasts.error(res.error ?? 'Could not rename the meeting')
  }
}
// Tabbed sections (2026-08-05 redesign): action items are the working surface
// and the default tab; Summary / Key decisions are one tap away. Active tab is
// URL state (?tab=) per the app convention (see TasksView).
type MeetingTab = 'items' | 'summary' | 'decisions'

const memberOptions = computed(() => members.value.map((m) => ({ value: m.id, label: m.name })))
// External contacts share the one picker, value-prefixed so ids can't collide;
// the trailing sentinel opens the "new contact" dialog.
const NEW_CONTACT = '__new__'
const contacts = ref<ExternalContact[]>([])
function pickerOptions(item: ActionItem) {
  const stagedUsers = staged[item.id] ?? []
  const stagedExt = stagedExternal[item.id] ?? []
  return [
    ...memberOptions.value.filter((o) => !stagedUsers.includes(o.value)),
    ...contacts.value
      .filter((c) => !stagedExt.includes(c.id))
      .map((c) => ({ value: `ext:${c.id}`, label: `${c.name} (external)` })),
    { value: NEW_CONTACT, label: 'New external contact…' },
  ]
}
const canManage = computed(() => {
  const role = auth.user?.role
  return !!meeting.value?.is_owner || role === 'admin' || role === 'superadmin'
})
const PROVIDER_LABELS: Record<string, string> = {
  fireflies: 'Fireflies',
  readai: 'Read.ai',
  plaud: 'Plaud',
}
const providerLabel = computed(
  () => PROVIDER_LABELS[meeting.value?.provider ?? ''] ?? meeting.value?.provider ?? '',
)
const openItems = computed(
  () => meeting.value?.action_items.filter((i) => i.status !== 'done') ?? [],
)
const doneItems = computed(
  () => meeting.value?.action_items.filter((i) => i.status === 'done') ?? [],
)

const tab = computed<MeetingTab>(() => {
  const q = route.query.tab
  if (q === 'summary') return 'summary'
  if (q === 'decisions' && (meeting.value?.key_decisions.length ?? 0) > 0) return 'decisions'
  return 'items' // default + fallback for bogus values
})
function setTab(next: string) {
  if (next === tab.value) return
  router.replace({ query: { ...route.query, tab: next === 'items' ? undefined : next } })
}
const tabItems = computed<TabItem[]>(() => {
  const list: TabItem[] = [
    { id: 'items', label: 'Action items', badge: openItems.value.length },
    { id: 'summary', label: 'Summary' },
  ]
  const decisions = meeting.value?.key_decisions.length ?? 0
  if (decisions > 0) list.push({ id: 'decisions', label: 'Key decisions', badge: decisions })
  return list
})

// Staged (not-yet-committed) assignee SET per action item (multi-assign:
// one shared task, many names). Seeded from the saved assignees, else the AI
// suggestion. Adding/removing chips only stages; the Assign button commits.
const staged = reactive<Record<string, string[]>>({})
// Parallel staged set of external CONTACT ids (unprefixed)
const stagedExternal = reactive<Record<string, string[]>>({})
function savedIds(item: ActionItem): string[] {
  return item.assignees.map((a) => a.id)
}
function savedExternalIds(item: ActionItem): string[] {
  return item.external_assignees.map((e) => e.id)
}
function seedStaged(items: ActionItem[]) {
  for (const i of items) {
    // Reloads (e.g. after committing one item) must not clear uncommitted
    // picks staged on the OTHER items — keep any entry that still differs
    // from what's saved; it's work in progress.
    const isDirty =
      i.id in staged &&
      (_differs(staged[i.id] ?? [], savedIds(i)) ||
        _differs(stagedExternal[i.id] ?? [], savedExternalIds(i)))
    if (isDirty) continue
    staged[i.id] = savedIds(i).length
      ? savedIds(i)
      : i.suggested_assignee_id
        ? [i.suggested_assignee_id]
        : []
    stagedExternal[i.id] = savedExternalIds(i)
  }
}
function _differs(a: string[], b: string[]): boolean {
  const sa = [...a].sort()
  const sb = [...b].sort()
  return sa.length !== sb.length || sa.some((v, i) => v !== sb[i])
}
/** Either staged set differs from what's saved — i.e. something to commit. */
function canCommit(item: ActionItem): boolean {
  return (
    _differs(staged[item.id] ?? [], savedIds(item)) ||
    _differs(stagedExternal[item.id] ?? [], savedExternalIds(item))
  )
}
function stageAdd(item: ActionItem, value: string) {
  if (!value) return
  if (value === NEW_CONTACT) {
    openContactDialog(item)
    return
  }
  if (value.startsWith('ext:')) {
    const id = value.slice(4)
    const set = stagedExternal[item.id] ?? (stagedExternal[item.id] = [])
    if (!set.includes(id)) set.push(id)
    return
  }
  const set = staged[item.id] ?? (staged[item.id] = [])
  if (!set.includes(value)) set.push(value)
}
function stageRemove(item: ActionItem, memberId: string) {
  staged[item.id] = (staged[item.id] ?? []).filter((id) => id !== memberId)
}
function stageRemoveExternal(item: ActionItem, contactId: string) {
  stagedExternal[item.id] = (stagedExternal[item.id] ?? []).filter((id) => id !== contactId)
}
function memberName(id: string): string {
  return members.value.find((m) => m.id === id)?.name ?? '—'
}
function contactName(id: string): string {
  return contacts.value.find((c) => c.id === id)?.name ?? '—'
}
// ---- bulk selection (JAG request: assign many items in one go) ----
const selected = ref<string[]>([])
const selectedCount = computed(() => selected.value.length)
function toggleSelect(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((s) => s !== id)
    : [...selected.value, id]
}
const allOpenSelected = computed(
  () => openItems.value.length > 0 && openItems.value.every((i) => selected.value.includes(i.id)),
)
function toggleSelectAll() {
  selected.value = allOpenSelected.value ? [] : openItems.value.map((i) => i.id)
}
function clearSelection() {
  selected.value = []
}

// The bulk dialog stages into its OWN sets — fully independent of the
// per-item staged maps (those keep their replace-set semantics).
const bulkOpen = ref(false)
const bulkAssigning = ref(false)
const bulkStaged = ref<string[]>([])
const bulkStagedExternal = ref<string[]>([])
function openBulkDialog() {
  bulkStaged.value = []
  bulkStagedExternal.value = []
  bulkOpen.value = true
}
const bulkPickerOptions = computed(() => [
  ...memberOptions.value.filter((o) => !bulkStaged.value.includes(o.value)),
  ...contacts.value
    .filter((c) => !bulkStagedExternal.value.includes(c.id))
    .map((c) => ({ value: `ext:${c.id}`, label: `${c.name} (external)` })),
  { value: NEW_CONTACT, label: 'New external contact…' },
])
function bulkStageAdd(value: string) {
  if (!value) return
  if (value === NEW_CONTACT) {
    openContactDialogForBulk()
    return
  }
  if (value.startsWith('ext:')) {
    const id = value.slice(4)
    if (!bulkStagedExternal.value.includes(id)) bulkStagedExternal.value.push(id)
    return
  }
  if (!bulkStaged.value.includes(value)) bulkStaged.value.push(value)
}

async function bulkAssign() {
  if (bulkAssigning.value || !selected.value.length) return
  bulkAssigning.value = true
  const res = await apiPost<{ unreachable?: string[] }>('/api/action-items/bulk-assign', {
    item_ids: selected.value,
    assigned_to: bulkStaged.value,
    external_contact_ids: bulkStagedExternal.value,
  }).finally(() => {
    bulkAssigning.value = false
  })
  if (!res.success) {
    toasts.error(res.error ?? 'Could not assign those items.')
    return
  }
  // Keep mid-edit per-item staged sets consistent: merge the bulk-added ids
  // in, or the next per-item "Update" (a replace-set) would strip them.
  for (const itemId of selected.value) {
    const set = staged[itemId] ?? (staged[itemId] = [])
    for (const id of bulkStaged.value) if (!set.includes(id)) set.push(id)
    const extSet = stagedExternal[itemId] ?? (stagedExternal[itemId] = [])
    for (const id of bulkStagedExternal.value) if (!extSet.includes(id)) extSet.push(id)
  }
  const people = bulkStaged.value.length + bulkStagedExternal.value.length
  toasts.success(
    `Assigned ${people} ${people === 1 ? 'person' : 'people'} to ${selected.value.length} ${selected.value.length === 1 ? 'item' : 'items'}`,
  )
  const unreachable = res.data?.unreachable ?? []
  if (unreachable.length) {
    toasts.error(
      `Heads up: ${unreachable.join(', ')} couldn't be notified — no email reached them. Share the task another way or add an email address.`,
    )
  }
  bulkOpen.value = false
  clearSelection()
  await load()
  void tasks.refresh()
}

function isAssignee(item: ActionItem): boolean {
  return item.assignees.some((a) => a.id === auth.user?.id)
}
function assigneeNames(item: ActionItem): string {
  return item.assignees.map((a) => a.name).join(', ')
}

async function load() {
  const res = await apiGet<MeetingDetail>(`/api/meetings/${route.params.id}`)
  if (!res.success || !res.data) notFound.value = true
  else {
    meeting.value = res.data
    seedStaged(res.data.action_items)
    // Items done/removed since selection drop out of the bulk selection
    const openIds = new Set(
      res.data.action_items.filter((i) => i.status !== 'done').map((i) => i.id),
    )
    selected.value = selected.value.filter((id) => openIds.has(id))
    ui.setTitle(res.data.title) // show the meeting name in the topbar
  }
  loading.value = false
}

onUnmounted(() => ui.setTitle(null))

onMounted(async () => {
  await load()
  const [m, c] = await Promise.all([
    apiGet<Member[]>('/api/org/members'),
    apiGet<ExternalContact[]>('/api/org/contacts'),
  ])
  members.value = m.data ?? []
  contacts.value = c.data ?? []
})

// The assign request sends the notification email inline, so it can
// take a beat — the button must visibly work (spinner + disabled) meanwhile.
const assigningId = ref<string | null>(null)
async function assign(item: ActionItem) {
  if (assigningId.value) return
  assigningId.value = item.id
  const res = await apiPost<{ unreachable?: string[] }>(
    `/api/action-items/${item.id}/assign`,
    {
      assigned_to: staged[item.id] ?? [],
      external_contact_ids: stagedExternal[item.id] ?? [],
    },
  ).finally(() => {
    assigningId.value = null
  })
  if (!res.success) {
    toasts.error(res.error ?? 'Could not assign that item.')
    return
  }
  toasts.success('Action item assigned')
  // External contacts not reached (no email on file, or the send failed):
  // the assignment stands, but the assigner must know.
  const unreachable = res.data?.unreachable ?? []
  if (unreachable.length) {
    toasts.error(
      `Heads up: ${unreachable.join(', ')} couldn't be notified — no email reached them. Share the task another way or add an email address.`,
    )
  }
  await load()
  void tasks.refresh()
}

// ---- inline "new external contact" dialog ----
const contactDialogOpen = ref(false)
const contactSaving = ref(false)
const contactForm = reactive({ name: '', email: '' })
// Where the saved contact lands: one item's staged set, or the bulk dialog's
type ContactTarget = { kind: 'item'; id: string } | { kind: 'bulk' } | null
let contactTarget: ContactTarget = null

function openContactDialog(item: ActionItem) {
  contactForm.name = contactForm.email = ''
  contactTarget = { kind: 'item', id: item.id }
  contactDialogOpen.value = true
}
// Dialog.vue's scroll-lock/focus-restore is per-instance — SWAP dialogs,
// never stack them: close bulk, open contact, reopen bulk on close.
function openContactDialogForBulk() {
  contactForm.name = contactForm.email = ''
  contactTarget = { kind: 'bulk' }
  bulkOpen.value = false
  contactDialogOpen.value = true
}
watch(contactDialogOpen, (open) => {
  if (!open && contactTarget?.kind === 'bulk') {
    contactTarget = null
    bulkOpen.value = true // staged refs survived the swap; nothing is lost
  }
})
async function saveContact() {
  if (!contactForm.name.trim() || contactSaving.value) return
  contactSaving.value = true
  const res = await apiPost<ExternalContact>('/api/org/contacts', {
    name: contactForm.name.trim(),
    email: contactForm.email.trim(),
  })
  contactSaving.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not save that contact.')
    return
  }
  contacts.value = [...contacts.value, res.data].sort((a, b) => a.name.localeCompare(b.name))
  if (contactTarget?.kind === 'item') {
    const set = stagedExternal[contactTarget.id] ?? (stagedExternal[contactTarget.id] = [])
    if (!set.includes(res.data.id)) set.push(res.data.id)
  } else if (contactTarget?.kind === 'bulk') {
    if (!bulkStagedExternal.value.includes(res.data.id)) bulkStagedExternal.value.push(res.data.id)
  }
  contactDialogOpen.value = false // bulk target: the watcher reopens the bulk dialog
  toasts.success(`Added ${res.data.name} — click Assign to notify them`)
}
const completingId = ref<string | null>(null)
async function complete(item: ActionItem) {
  if (completingId.value) return
  completingId.value = item.id
  const res = await apiPost(`/api/action-items/${item.id}/complete`).finally(() => {
    completingId.value = null
  })
  if (!res.success) {
    toasts.error(res.error ?? 'Could not mark that done.')
    return
  }
  toasts.success('Marked done')
  await load()
  void tasks.refresh()
}
// ---- manual add / edit / remove / undo of action items ----
const addOpen = ref(false)
const addSaving = ref(false)
const addForm = reactive({ task: '', owner: '', deadline: '', due: '' })
const editTarget = ref<ActionItem | null>(null)
const removeTarget = ref<ActionItem | null>(null)
const removingItem = ref(false)

function openAdd() {
  editTarget.value = null
  addForm.task = addForm.owner = addForm.deadline = addForm.due = ''
  addOpen.value = true
}
function openEdit(item: ActionItem) {
  editTarget.value = item
  addForm.task = item.task
  addForm.owner = item.owner === 'TBD' ? '' : item.owner
  addForm.deadline = item.deadline === 'Not specified' ? '' : item.deadline
  addForm.due = item.due_date ?? ''
  addOpen.value = true
}

function isOverdue(item: ActionItem): boolean {
  if (item.status === 'done' || !item.due_date) return false
  return new Date(`${item.due_date}T23:59:59`) < new Date()
}

function formatDue(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function canUndo(item: ActionItem): boolean {
  return item.status === 'done' && (isAssignee(item) || canManage.value)
}

async function saveItem() {
  const task = addForm.task.trim()
  if (!task) return
  addSaving.value = true
  let res
  if (editTarget.value) {
    // PATCH all three — blank owner/deadline revert to the server defaults
    res = await apiPatch(`/api/action-items/${editTarget.value.id}`, {
      task,
      owner: addForm.owner.trim(),
      deadline: addForm.deadline.trim(),
      due_date: addForm.due || null, // clearing the field clears the date
    })
  } else {
    const body: Record<string, string> = { task }
    if (addForm.owner.trim()) body.owner = addForm.owner.trim()
    if (addForm.deadline.trim()) body.deadline = addForm.deadline.trim()
    if (addForm.due) body.due_date = addForm.due
    res = await apiPost(`/api/meetings/${route.params.id}/action-items`, body)
  }
  addSaving.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not save the action item.')
    return
  }
  toasts.success(editTarget.value ? 'Action item updated' : 'Action item added')
  addForm.task = addForm.owner = addForm.deadline = addForm.due = ''
  editTarget.value = null
  addOpen.value = false
  await load()
}

async function removeItem() {
  if (!removeTarget.value) return
  removingItem.value = true
  const res = await apiDelete(`/api/action-items/${removeTarget.value.id}`)
  removingItem.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not remove that item.')
    return
  }
  removeTarget.value = null
  tasks.refresh()
  toasts.success('Action item removed')
  await load()
}

async function undo(item: ActionItem) {
  const res = await apiPost(`/api/action-items/${item.id}/reopen`)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not undo that.')
    return
  }
  tasks.refresh()
  toasts.success('Marked as not done')
  await load()
}

async function removeMeeting() {
  deleting.value = true
  const res = await apiDelete(`/api/meetings/${route.params.id}`)
  deleting.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not delete this meeting.')
    return
  }
  confirmDelete.value = false
  tasks.refresh() // assigned-items count may have changed with the deleted items
  toasts.success('Meeting deleted')
  router.push('/dashboard')
}

async function reprocess() {
  reprocessing.value = true
  const res = await apiPost<MeetingDetail>(`/api/meetings/${route.params.id}/reprocess`)
  reprocessing.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not run analysis.')
    return
  }
  if (res.data) {
    meeting.value = res.data
    seedStaged(res.data.action_items)
  }
  toasts.success('Analysis complete')
}
</script>

<template>
  <AppLayout>
    <RouterLink to="/dashboard" class="back-link">
      <ArrowLeft aria-hidden="true" /> Dashboard
    </RouterLink>

    <div v-if="loading" class="detail">
      <Skeleton width="45%" height="1.8rem" />
      <Skeleton width="30%" height="0.9rem" />
      <Skeleton width="100%" height="120px" radius="var(--radius-lg)" />
      <Skeleton width="100%" height="160px" radius="var(--radius-lg)" />
    </div>

    <EmptyState v-else-if="notFound" title="Meeting not found" compact>
      This meeting doesn't exist or you don't have access to it.
    </EmptyState>

    <div v-else-if="meeting" class="detail">
      <header class="detail-header">
        <div class="detail-meta-row">
          <p class="detail-meta">
            {{ meeting.date }} · {{ meeting.duration }}
            <template v-if="meeting.host"> · Hosted by {{ meeting.host }}</template>
            <template v-if="meeting.participants"> · {{ meeting.participants }}</template>
          </p>
          <span class="header-actions">
            <a
              v-if="meeting.source_url"
              class="fireflies-link"
              :href="meeting.source_url"
              target="_blank"
              rel="noopener"
            >
              <ExternalLink aria-hidden="true" />
              View in {{ providerLabel }}
            </a>
            <Tooltip v-if="canManage" label="Rename meeting" side="left">
              <IconButton
                label="Rename meeting"
                :show-title="false"
                @click="openRename"
              >
                <Pencil aria-hidden="true" />
              </IconButton>
            </Tooltip>
            <Tooltip v-if="canManage" label="Delete meeting" side="left">
              <IconButton
                label="Delete meeting"
                :show-title="false"
                class="delete-btn"
                @click="confirmDelete = true"
              >
                <Trash2 aria-hidden="true" />
              </IconButton>
            </Tooltip>
          </span>
        </div>
        <div v-if="meeting.summary !== null" class="stat-row">
          <span class="stat"><strong>{{ meeting.key_decisions.length }}</strong> decisions</span>
          <span class="stat stat--open"><strong>{{ openItems.length }}</strong> open</span>
          <span class="stat stat--done"><strong>{{ doneItems.length }}</strong> done</span>
        </div>
      </header>

      <Dialog
        v-model:open="renameOpen"
        title="Rename meeting"
        description="The new name shows everywhere — dashboard, tasks, chat citations, and emails sent from now on."
        :width="440"
      >
        <AppInput
          v-model="renameTitle"
          label="Meeting name"
          required
          @keydown.enter="saveRename"
        />
        <template #footer>
          <AppButton variant="ghost" @click="renameOpen = false">Cancel</AppButton>
          <AppButton
            :disabled="!renameTitle.trim()"
            :loading="renameSaving"
            @click="saveRename"
          >
            Save name
          </AppButton>
        </template>
      </Dialog>

      <Dialog
        v-model:open="confirmDelete"
        :title="`Delete “${meeting.title}”?`"
        description="This action cannot be undone."
      >
        <p>
          The meeting, its summary, and all
          {{ meeting.action_items.length }} action item{{
            meeting.action_items.length === 1 ? '' : 's'
          }}
          will be permanently removed for everyone.
        </p>
        <template #footer>
          <AppButton variant="ghost" @click="confirmDelete = false">Cancel</AppButton>
          <AppButton variant="danger" :loading="deleting" @click="removeMeeting">
            Delete meeting
          </AppButton>
        </template>
      </Dialog>

      <div v-if="meeting.summary === null" class="ai-off">
        <TriangleAlert aria-hidden="true" />
        <div class="ai-off-body">
          <span>
            This meeting was captured but not analyzed — your organization has no Anthropic API
            key. An admin can add one, then run analysis to generate the summary and action items.
          </span>
          <AppButton
            v-if="canManage"
            class="cta-glow"
            variant="primary"
            size="sm"
            :loading="reprocessing"
            :disabled="reprocessing"
            @click="reprocess"
          >
            Run AI analysis
          </AppButton>
        </div>
      </div>

      <Tabs
        v-if="meeting.summary !== null"
        id-base="meeting"
        label="Meeting sections"
        :items="tabItems"
        :model-value="tab"
        @update:model-value="setTab"
      />

      <section
        v-show="meeting.summary === null || tab === 'items'"
        id="meeting-panel-items"
        role="tabpanel"
        aria-labelledby="meeting-tab-items"
      >
      <AppCard>
        <div class="items-head">
          <h2 class="label">Action items</h2>
          <AppButton v-if="canManage" variant="outline" size="sm" @click="openAdd">
            <template #icon><Plus /></template>
            Add item
          </AppButton>
        </div>
        <p v-if="meeting.action_items.length === 0" class="muted">No action items.</p>
        <template v-else>
          <div v-if="canManage && selectedCount" class="bulk-bar">
            <span class="bulk-count">{{ selectedCount }} selected</span>
            <button
              v-if="!allOpenSelected"
              type="button"
              class="bulk-link"
              @click="toggleSelectAll"
            >
              Select all open ({{ openItems.length }})
            </button>
            <span class="bulk-spacer" />
            <AppButton size="sm" @click="openBulkDialog">Assign selected</AppButton>
            <AppButton size="sm" variant="ghost" @click="clearSelection">Clear</AppButton>
          </div>
          <ul class="items">
            <li v-for="item in [...openItems, ...doneItems]" :key="item.id" class="item">
              <input
                v-if="canManage && item.status !== 'done'"
                type="checkbox"
                class="item-check"
                :checked="selected.includes(item.id)"
                :aria-label="`Select ${item.task}`"
                @change="toggleSelect(item.id)"
              />
              <div v-if="item.assignees.length" class="item-avatars">
                <UserAvatar
                  v-for="a in item.assignees.slice(0, 3)"
                  :key="a.id"
                  :name="a.name"
                  size="sm"
                  tone="navy"
                />
              </div>
              <span v-else class="item-unassigned" aria-hidden="true" />
              <div class="item-main">
                <span class="item-task" :class="{ 'item-task--done': item.status === 'done' }">
                  {{ item.task }}
                </span>
                <span class="item-meta">
                  {{ item.owner }} · {{ item.deadline }}
                  <template v-if="item.due_date"> · due {{ formatDue(item.due_date) }}</template>
                  <template v-if="item.assignees.length"> · {{ assigneeNames(item) }}</template>
                  <template v-for="ext in item.external_assignees" :key="ext.id">
                    <template v-if="ext.completed_at"> · done by {{ ext.name }} (external)</template>
                  </template>
                </span>
              </div>
              <Badge v-if="isOverdue(item)" tone="danger">Overdue</Badge>
              <StatusPill :status="item.status" />
              <div class="item-actions">
                <!-- Pick only stages the choice (pre-filled from the AI suggestion
                     when there is one); the Assign button below commits it. -->
                <template v-if="item.status !== 'done' && canManage">
                  <span
                    v-for="id in staged[item.id] ?? []"
                    :key="id"
                    class="assignee-chip"
                  >
                    {{ memberName(id) }}
                    <button
                      type="button"
                      class="chip-x"
                      :aria-label="`Remove ${memberName(id)}`"
                      @click="stageRemove(item, id)"
                    >×</button>
                  </span>
                  <span
                    v-for="id in stagedExternal[item.id] ?? []"
                    :key="`ext-${id}`"
                    class="assignee-chip assignee-chip--external"
                  >
                    {{ contactName(id) }}
                    <Badge tone="neutral" size="sm">external</Badge>
                    <button
                      type="button"
                      class="chip-x"
                      :aria-label="`Remove ${contactName(id)}`"
                      @click="stageRemoveExternal(item, id)"
                    >×</button>
                  </span>
                  <AppSelect
                    :options="pickerOptions(item)"
                    placeholder="Add person…"
                    model-value=""
                    @update:model-value="(v: string) => stageAdd(item, v)"
                  />
                  <!-- Always present for a consistent layout; disabled until the
                       staged set differs from what's saved. -->
                  <AppButton
                    size="sm"
                    :loading="assigningId === item.id"
                    :disabled="!canCommit(item) || assigningId !== null"
                    @click="assign(item)"
                  >
                    <template #icon><Check /></template>
                    {{ (item.assignees.length || item.external_assignees.length) && canCommit(item) ? 'Update' : 'Assign' }}
                  </AppButton>
                </template>
                <AppButton
                  v-if="item.status !== 'done' && isAssignee(item)"
                  variant="outline"
                  size="sm"
                  :loading="completingId === item.id"
                  :disabled="completingId !== null"
                  @click="complete(item)"
                >
                  Mark done
                </AppButton>
                <AppButton v-if="canUndo(item)" variant="outline" size="sm" @click="undo(item)">
                  <template #icon><RotateCcw /></template>
                  Undo
                </AppButton>
                <IconButton
                  v-if="canManage"
                  label="Edit action item"
                  class="item-edit"
                  @click="openEdit(item)"
                >
                  <Pencil aria-hidden="true" />
                </IconButton>
                <IconButton
                  v-if="canManage"
                  label="Remove action item"
                  class="item-remove"
                  @click="removeTarget = item"
                >
                  <X aria-hidden="true" />
                </IconButton>
              </div>
            </li>
          </ul>
        </template>
      </AppCard>
      </section>

      <section
        v-if="meeting.summary !== null"
        v-show="tab === 'summary'"
        id="meeting-panel-summary"
        role="tabpanel"
        aria-labelledby="meeting-tab-summary"
      >
        <AppCard variant="accent">
          <!-- Structured Markdown from the analysis; sanitized in renderMarkdown.
               Pre-2.0 plain-paragraph summaries render unchanged. -->
          <div class="prose summary-prose" v-html="renderMarkdown(meeting.summary)" />
        </AppCard>
      </section>

      <section
        v-if="meeting.key_decisions.length"
        v-show="tab === 'decisions'"
        id="meeting-panel-decisions"
        role="tabpanel"
        aria-labelledby="meeting-tab-decisions"
      >
        <AppCard>
          <ol class="decisions">
            <li v-for="(d, i) in meeting.key_decisions" :key="i" class="decision">
              <span class="decision-num">{{ i + 1 }}</span>
              <span>{{ d }}</span>
            </li>
          </ol>
        </AppCard>
      </section>

      <!-- Bulk assign: adds the picked people to EVERY selected item -->
      <Dialog
        v-model:open="bulkOpen"
        :title="`Assign ${selectedCount} ${selectedCount === 1 ? 'item' : 'items'}`"
        description="People are added to each selected item — no one is removed."
      >
        <div class="bulk-pick">
          <span
            v-for="id in bulkStaged"
            :key="id"
            class="assignee-chip"
          >
            {{ memberName(id) }}
            <button
              type="button"
              class="chip-x"
              :aria-label="`Remove ${memberName(id)}`"
              @click="bulkStaged = bulkStaged.filter((s) => s !== id)"
            >×</button>
          </span>
          <span
            v-for="id in bulkStagedExternal"
            :key="`ext-${id}`"
            class="assignee-chip assignee-chip--external"
          >
            {{ contactName(id) }}
            <Badge tone="neutral" size="sm">external</Badge>
            <button
              type="button"
              class="chip-x"
              :aria-label="`Remove ${contactName(id)}`"
              @click="bulkStagedExternal = bulkStagedExternal.filter((s) => s !== id)"
            >×</button>
          </span>
          <AppSelect
            :options="bulkPickerOptions"
            placeholder="Add person…"
            model-value=""
            @update:model-value="(v: string) => bulkStageAdd(v)"
          />
        </div>
        <template #footer>
          <AppButton variant="ghost" type="button" @click="bulkOpen = false">Cancel</AppButton>
          <AppButton
            :loading="bulkAssigning"
            :disabled="(!bulkStaged.length && !bulkStagedExternal.length) || bulkAssigning"
            @click="bulkAssign"
          >
            <template #icon><Check /></template>
            Assign to {{ selectedCount }} {{ selectedCount === 1 ? 'item' : 'items' }}
          </AppButton>
        </template>
      </Dialog>

      <!-- New external contact (opened from the assign picker's sentinel) -->
      <Dialog v-model:open="contactDialogOpen" title="New external contact">
        <form class="add-form" @submit.prevent="saveContact">
          <AppInput v-model="contactForm.name" label="Name" required placeholder="e.g. Bob Alvarez" />
          <AppInput
            v-model="contactForm.email"
            label="Email"
            type="email"
            required
            placeholder="user@example.com"
          />
          <p class="contact-hint">
            They'll get the task by email with a Mark-done button — no app
            account needed.
          </p>
          <div class="add-form-actions">
            <AppButton variant="ghost" type="button" @click="contactDialogOpen = false">Cancel</AppButton>
            <AppButton
              type="submit"
              :loading="contactSaving"
              :disabled="!contactForm.name.trim() || !contactForm.email.trim()"
            >
              Save contact
            </AppButton>
          </div>
        </form>
      </Dialog>

      <!-- Add an item the AI missed, or edit an existing one (shared form) -->
      <Dialog v-model:open="addOpen" :title="editTarget ? 'Edit action item' : 'Add action item'">
        <form class="add-form" @submit.prevent="saveItem">
          <AppInput v-model="addForm.task" label="Task" required placeholder="What needs to happen?" />
          <div class="add-form-row">
            <AppInput v-model="addForm.owner" label="Owner (optional)" placeholder="e.g. Sam" />
            <AppInput v-model="addForm.deadline" label="Deadline (optional)" placeholder="e.g. Friday" />
          </div>
          <AppInput v-model="addForm.due" type="date" label="Due date (optional)" />
        </form>
        <template #footer>
          <AppButton variant="ghost" @click="addOpen = false">Cancel</AppButton>
          <AppButton :loading="addSaving" :disabled="!addForm.task.trim()" @click="saveItem">
            {{ editTarget ? 'Save changes' : 'Add item' }}
          </AppButton>
        </template>
      </Dialog>

      <!-- Confirm removing an item -->
      <Dialog
        :open="removeTarget !== null"
        title="Remove this action item?"
        description="This cannot be undone."
        @update:open="(v: boolean) => { if (!v) removeTarget = null }"
      >
        <p v-if="removeTarget" class="remove-task">“{{ removeTarget.task }}”</p>
        <template #footer>
          <AppButton variant="ghost" @click="removeTarget = null">Cancel</AppButton>
          <AppButton variant="danger" :loading="removingItem" @click="removeItem">Remove</AppButton>
        </template>
      </Dialog>
    </div>

    <!-- Docked chat: fixed bar at the bottom, expands over the page on ask -->
    <template #dock>
      <MeetingChatDock
        v-if="meeting && meeting.summary !== null && !notFound"
        :meeting-id="meeting.id"
      />
    </template>
  </AppLayout>
</template>

<style scoped>
.back-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  margin-bottom: var(--space-5);
}
.back-link svg { width: 16px; height: 16px; }

.detail { display: flex; flex-direction: column; gap: var(--space-5); }
.detail-meta {
  color: var(--text-muted);
  font: var(--text-body-sm);
  margin-top: var(--space-1);
  /* Real-data guard: unbroken strings (URLs, emails) must wrap, not widen */
  overflow-wrap: anywhere;
  min-width: 0;
}

.detail-meta-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.delete-btn { color: var(--text-muted); }
.delete-btn:hover { color: var(--red-500); }

.header-actions {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-5);
  flex-shrink: 0;
}
.fireflies-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font: var(--fw-medium) var(--fs-sm) var(--font-body);
  color: var(--text-muted);
  text-decoration: none;
}
.fireflies-link:hover { color: var(--orange-600, var(--orange-500)); }
.fireflies-link svg { width: 15px; height: 15px; }

/* Structured summary — compact heading rhythm inside the accent card */
.summary-prose :deep(h3) {
  font: var(--fw-semibold) var(--fs-sm) var(--font-display);
  color: var(--text-strong);
  margin: var(--space-4) 0 var(--space-2);
}
.summary-prose :deep(h3:first-child) { margin-top: 0; }
.summary-prose :deep(ul) { margin: 0 0 var(--space-2); padding-left: var(--space-5); }
.summary-prose :deep(li) { margin-bottom: var(--space-1); }
.summary-prose :deep(p) { margin: 0 0 var(--space-2); }

.items-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

/* ---- bulk selection ---- */
.item-check {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  accent-color: var(--orange-500);
  cursor: pointer;
}
.bulk-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);
  padding: var(--space-2) var(--space-3);
  background: var(--surface-sunken);
  border-radius: var(--radius-md);
}
.bulk-count {
  font: var(--text-body-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
}
.bulk-link {
  border: none;
  background: none;
  padding: 0;
  font: var(--text-body-sm);
  color: var(--orange-600);
  cursor: pointer;
  text-decoration: underline;
}
.bulk-spacer { flex: 1; }
.bulk-pick {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.add-form { display: flex; flex-direction: column; gap: var(--space-4); }
.add-form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
@media (max-width: 640px) {
  .add-form-row { grid-template-columns: 1fr; }
}
.remove-task { color: var(--text-muted); font-style: italic; }
.item-edit { color: var(--text-faint); }
.item-edit:hover { color: var(--text-strong); }
.item-remove { color: var(--text-faint); }
.item-remove:hover { color: var(--red-500); }
.muted { color: var(--text-muted); }

.stat-row { display: flex; gap: var(--space-4); margin-top: var(--space-3); }
.stat { font: var(--text-body-sm); color: var(--text-muted); }
.stat strong {
  font-family: var(--font-display);
  font-size: var(--fs-md);
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
.stat--open strong { color: var(--orange-600); }
.stat--done strong { color: var(--green-500); }

.ai-off {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--amber-100);
  color: #8a6206;
  font: var(--text-body-sm);
}
.ai-off svg { width: 20px; height: 20px; flex-shrink: 0; }
.ai-off-body { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); }
.cta-glow { box-shadow: var(--shadow-accent); }

.summary-text { line-height: var(--lh-relaxed); color: var(--text-body); margin-top: var(--space-2); }

.decisions {
  margin: var(--space-3) 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.decision {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  color: var(--text-body);
  line-height: var(--lh-normal);
}
.decision-num {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: var(--radius-pill);
  background: var(--navy-050, var(--neutral-100));
  color: var(--navy-700);
  font-family: var(--font-display);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-bold);
}

.items { list-style: none; padding: 0; margin-top: var(--space-3); display: flex; flex-direction: column; }
.item {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.item:last-child { border-bottom: none; }
.item-unassigned {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-pill);
  border: 1.5px dashed var(--border-default);
  flex-shrink: 0;
}
/* Keep a sensible min so the actions cluster wraps to its own line instead of
   overflowing when the window is narrow. */
.item-main { display: flex; flex-direction: column; gap: var(--space-1); flex: 1 1 240px; min-width: 0; }
/* overflow-wrap guards: AI-extracted task text can carry unbroken strings */
.item-task { font-weight: var(--fw-medium); color: var(--text-strong); overflow-wrap: anywhere; min-width: 0; }
/* Done: de-emphasize with muted colour, not a strikethrough (the pill already says "done"). */
.item-task--done { color: var(--text-muted); font-weight: var(--fw-regular); }
.item-meta { font: var(--text-body-sm); color: var(--text-muted); overflow-wrap: anywhere; min-width: 0; }
.item-actions { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: var(--space-2); }

@media (max-width: 639px) {
  .item { flex-wrap: wrap; }
  .item-main { flex: 1 1 100%; order: 3; }
  .item-actions { flex-wrap: wrap; }
}

.item-avatars {
  display: flex;
}
.item-avatars > * + * {
  margin-left: -8px;
}
.assignee-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  background: var(--surface-app);
  border: 1px solid var(--border-default);
  border-radius: 999px;
  padding: 2px 6px 2px 10px;
  white-space: nowrap;
}
/* External contacts: dashed ring marks "outside the org" at a glance */
.assignee-chip--external {
  border-style: dashed;
  background: var(--surface-sunken);
}
.contact-hint {
  font: var(--text-body-sm);
  color: var(--text-muted);
}
.chip-x {
  border: none;
  background: none;
  color: var(--text-muted);
  font-size: var(--fs-sm);
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}
.chip-x:hover { color: var(--red-500); }
</style>
