<script setup lang="ts">
import { ArrowLeft, BookUser, Copy, MailPlus, Pencil, Trash2, UserMinus, UserPlus, Users } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import AppInput from '../components/ui/AppInput.vue'
import AppSelect from '../components/ui/AppSelect.vue'
import Badge from '../components/ui/Badge.vue'
import Dialog from '../components/ui/Dialog.vue'
import IconButton from '../components/ui/IconButton.vue'
import UserAvatar from '../components/ui/UserAvatar.vue'
import { apiDelete, apiGet, apiPatch, apiPost } from '../lib/api'
import { useToastStore } from '../stores/toasts'

const toasts = useToastStore()

interface Member {
  id: string
  name: string
  email: string
  role: 'superadmin' | 'admin' | 'project_manager' | 'member'
  created_at: string
  is_self: boolean
}
interface ExternalContact {
  id: string
  name: string
  email: string | null
}
interface PendingInvite {
  id: string
  email: string
  role: string
  invite_url: string
  expires_at: string
  is_expired: boolean
  created_at: string
}

const ROLE_OPTIONS = [
  { value: 'member', label: 'Member' },
  { value: 'project_manager', label: 'Project Manager' },
  { value: 'admin', label: 'Admin' },
]

/** 'project_manager' → 'project manager' for badges */
function roleLabel(role: string): string {
  return role.replace(/_/g, ' ')
}

const members = ref<Member[]>([])
const invites = ref<PendingInvite[]>([])
const loading = ref(true)

// Invite form
const inviteEmail = ref('')
const inviteRole = ref('member')
const inviting = ref(false)
const copiedId = ref<string | null>(null)

const canInvite = computed(() => /.+@.+\..+/.test(inviteEmail.value.trim()))

const contacts = ref<ExternalContact[]>([])

async function loadAll() {
  loading.value = true
  const [m, i, c] = await Promise.all([
    apiGet<Member[]>('/api/admin/members'),
    apiGet<PendingInvite[]>('/api/admin/invites'),
    apiGet<ExternalContact[]>('/api/org/contacts'),
  ])
  members.value = m.data ?? []
  invites.value = i.data ?? []
  contacts.value = c.data ?? []
  loading.value = false
}

async function sendInvite() {
  if (!canInvite.value) return
  inviting.value = true
  const res = await apiPost<{ invite: PendingInvite }>('/api/admin/members/invite', {
    email: inviteEmail.value.trim(),
    role: inviteRole.value,
  })
  inviting.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not send the invite.')
    return
  }
  toasts.success(`Invite sent to ${inviteEmail.value.trim()}`)
  inviteEmail.value = ''
  inviteRole.value = 'member'
  await loadAll()
}

async function changeRole(member: Member, role: string) {
  if (role === member.role) return
  const res = await apiPatch<Member>(`/api/admin/members/${member.id}/role`, { role })
  if (!res.success) {
    toasts.error(res.error ?? 'Could not change the role.')
    await loadAll() // resync the select to the true value
    return
  }
  toasts.success(`${member.name} is now ${role}`)
  await loadAll()
}

// Removing a member: staged behind a confirm Dialog (destructive — it signs
// them out everywhere; their meetings stay with the org).
const removeTarget = ref<Member | null>(null)
const removing = ref(false)
async function removeMember() {
  if (!removeTarget.value) return
  removing.value = true
  const res = await apiDelete<{ removed: string }>(
    `/api/admin/members/${removeTarget.value.id}`,
  )
  removing.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not remove the member.')
    return
  }
  toasts.info(`${res.data?.removed ?? 'Member'} removed from the team`)
  removeTarget.value = null
  await loadAll()
}

async function revoke(invite: PendingInvite) {
  const res = await apiDelete(`/api/admin/invites/${invite.id}`)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not revoke the invite.')
    return
  }
  toasts.info(`Invite to ${invite.email} revoked`)
  await loadAll()
}

async function copyLink(invite: PendingInvite) {
  const link = new URL(invite.invite_url, window.location.origin).toString()
  await navigator.clipboard.writeText(link)
  toasts.success('Invite link copied')
  copiedId.value = invite.id
  setTimeout(() => (copiedId.value = null), 2000)
}

// ---- external contacts (org contact book — people tasks go to) ----
const contactDialogOpen = ref(false)
const contactEditing = ref<ExternalContact | null>(null) // null = creating
const contactSaving = ref(false)
const contactForm = ref({ name: '', email: '' })

function openContactNew() {
  contactEditing.value = null
  contactForm.value = { name: '', email: '' }
  contactDialogOpen.value = true
}
function openContactEdit(contact: ExternalContact) {
  contactEditing.value = contact
  contactForm.value = {
    name: contact.name,
    email: contact.email ?? '',
  }
  contactDialogOpen.value = true
}
async function saveContact() {
  if (!contactForm.value.name.trim() || contactSaving.value) return
  contactSaving.value = true
  const body = {
    name: contactForm.value.name.trim(),
    email: contactForm.value.email.trim(),
  }
  const res = contactEditing.value
    ? await apiPatch<ExternalContact>(`/api/org/contacts/${contactEditing.value.id}`, body)
    : await apiPost<ExternalContact>('/api/org/contacts', body)
  contactSaving.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not save the contact.')
    return
  }
  toasts.success(
    contactEditing.value
      ? `${body.name} updated — future assignments use the new details`
      : `${body.name} added to external contacts`,
  )
  contactDialogOpen.value = false
  await loadAll()
}
async function deleteContact(contact: ExternalContact) {
  const res = await apiDelete(`/api/org/contacts/${contact.id}`)
  if (!res.success) {
    // 409 while they still hold assigned tasks — surfaced as-is
    toasts.error(res.error ?? 'Could not delete the contact.')
    return
  }
  toasts.info(`${contact.name} removed from external contacts`)
  await loadAll()
}
function contactReach(contact: ExternalContact): string {
  return contact.email ?? 'no email — can\'t be notified'
}

function roleTone(role: string) {
  if (role === 'superadmin') return 'info'
  if (role === 'admin') return 'accent'
  if (role === 'project_manager') return 'success'
  return 'neutral'
}

onMounted(loadAll)
</script>

<template>
  <AppLayout>
    <div class="team">
      <RouterLink to="/settings" class="back-link">
        <ArrowLeft aria-hidden="true" /> Settings
      </RouterLink>
      <header class="team-head">
        <p class="page-eyebrow label">Team</p>
        <p class="page-sub">Invite teammates, set roles, and manage pending invitations.</p>
      </header>

      <AppCard>
        <h2 class="card-title">
          <UserPlus class="title-ic" aria-hidden="true" />
          Invite a teammate
        </h2>
        <p class="muted">
          They'll sign in with Microsoft or Google using this email. Admins manage the
          team; project managers run Client Reports for their own projects; members
          use the workspace.
        </p>
        <form class="invite-form" @submit.prevent="sendInvite">
          <AppInput
            v-model="inviteEmail"
            label="Email"
            type="email"
            placeholder="user@example.com"
            autocomplete="off"
          />
          <AppSelect v-model="inviteRole" label="Role" :options="ROLE_OPTIONS" />
          <AppButton type="submit" :loading="inviting" :disabled="!canInvite || inviting">
            Send invite
          </AppButton>
        </form>
      </AppCard>

      <AppCard>
        <h2 class="card-title">
          <Users class="title-ic" aria-hidden="true" />
          Members
          <Badge tone="neutral" size="sm">{{ members.length }}</Badge>
        </h2>
        <p v-if="loading" class="muted">Loading…</p>
        <ul v-else class="member-list">
          <li v-for="m in members" :key="m.id" class="member-row">
            <UserAvatar :name="m.name" />
            <div class="member-main">
              <span class="member-name">
                {{ m.name }}
                <span v-if="m.is_self" class="member-you">You</span>
              </span>
              <span class="member-email">{{ m.email }}</span>
            </div>
            <div class="member-role">
              <AppSelect
                v-if="!m.is_self && m.role !== 'superadmin'"
                size="sm"
                :options="ROLE_OPTIONS"
                :model-value="m.role"
                @update:model-value="(v: string) => changeRole(m, v)"
              />
              <Badge v-else :tone="roleTone(m.role)">{{ roleLabel(m.role) }}</Badge>
              <IconButton
                v-if="!m.is_self && m.role !== 'superadmin'"
                label="Remove member"
                class="member-remove"
                @click="removeTarget = m"
              >
                <UserMinus aria-hidden="true" />
              </IconButton>
            </div>
          </li>
        </ul>
      </AppCard>

      <Dialog
        :open="removeTarget !== null"
        :title="`Remove ${removeTarget?.name ?? 'this member'}?`"
        description="They are signed out immediately and lose access to the workspace."
        @update:open="(v: boolean) => { if (!v) removeTarget = null }"
      >
        <p class="muted">
          Their meetings stay with the organization, and any tasks assigned to them
          return to the unassigned pool. They can be invited again later.
        </p>
        <template #footer>
          <AppButton variant="ghost" @click="removeTarget = null">Cancel</AppButton>
          <AppButton variant="danger" :loading="removing" @click="removeMember">
            Remove member
          </AppButton>
        </template>
      </Dialog>

      <AppCard>
        <h2 class="card-title">
          <BookUser class="title-ic" aria-hidden="true" />
          External contacts
          <Badge tone="neutral" size="sm">{{ contacts.length }}</Badge>
          <span class="title-spacer" />
          <AppButton variant="outline" size="sm" @click="openContactNew">Add contact</AppButton>
        </h2>
        <p class="muted">
          People outside the app you assign tasks to — they're notified by email
          with a mark-done button, no account needed. Email changes apply to
          future assignments (re-assign an open task to resend).
        </p>
        <p v-if="!loading && contacts.length === 0" class="muted">
          No external contacts yet. Add one here or straight from a meeting's assign dropdown.
        </p>
        <ul v-else class="invite-list">
          <li v-for="c in contacts" :key="c.id" class="invite-row">
            <div class="invite-main">
              <span class="invite-email">{{ c.name }}</span>
              <span class="contact-reach">{{ contactReach(c) }}</span>
            </div>
            <div class="invite-actions">
              <button type="button" class="chip" @click="openContactEdit(c)">
                <Pencil class="chip-ic" aria-hidden="true" /> Edit
              </button>
              <button
                type="button"
                class="chip chip--icon chip--danger"
                aria-label="Delete contact"
                title="Delete contact"
                @click="deleteContact(c)"
              >
                <Trash2 class="chip-ic" aria-hidden="true" />
              </button>
            </div>
          </li>
        </ul>
      </AppCard>

      <Dialog
        v-model:open="contactDialogOpen"
        :title="contactEditing ? `Edit ${contactEditing.name}` : 'New external contact'"
      >
        <form class="contact-form" @submit.prevent="saveContact">
          <AppInput v-model="contactForm.name" label="Name" required placeholder="e.g. Bob Alvarez" />
          <AppInput
            v-model="contactForm.email"
            label="Email"
            type="email"
            required
            placeholder="user@example.com"
          />
          <p class="muted">Task notifications go to this address.</p>
          <div class="contact-form-actions">
            <AppButton variant="ghost" type="button" @click="contactDialogOpen = false">
              Cancel
            </AppButton>
            <AppButton
              type="submit"
              :loading="contactSaving"
              :disabled="!contactForm.name.trim() || !contactForm.email.trim()"
            >
              {{ contactEditing ? 'Save changes' : 'Add contact' }}
            </AppButton>
          </div>
        </form>
      </Dialog>

      <AppCard v-if="invites.length">
        <h2 class="card-title">
          <MailPlus class="title-ic" aria-hidden="true" />
          Pending invitations
          <Badge tone="neutral" size="sm">{{ invites.length }}</Badge>
        </h2>
        <ul class="invite-list">
          <li v-for="inv in invites" :key="inv.id" class="invite-row">
            <div class="invite-main">
              <span class="invite-email">{{ inv.email }}</span>
              <div class="invite-meta">
                <Badge :tone="roleTone(inv.role)" size="sm">{{ roleLabel(inv.role) }}</Badge>
                <Badge v-if="inv.is_expired" tone="danger" size="sm">Expired</Badge>
              </div>
            </div>
            <div class="invite-actions">
              <button type="button" class="chip" @click="copyLink(inv)">
                <Copy class="chip-ic" aria-hidden="true" />
                {{ copiedId === inv.id ? 'Copied' : 'Copy link' }}
              </button>
              <button
                type="button"
                class="chip chip--icon chip--danger"
                aria-label="Revoke invite"
                title="Revoke invite"
                @click="revoke(inv)"
              >
                <Trash2 class="chip-ic" aria-hidden="true" />
              </button>
            </div>
          </li>
        </ul>
      </AppCard>
    </div>
  </AppLayout>
</template>

<style scoped>
.team {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
  max-width: var(--content-max-width);
}
/* Back to Settings — the mobile entry point (desktop uses the sidebar) */
.back-link {
  display: none;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
}
.back-link svg { width: 16px; height: 16px; }
@media (max-width: 1023px) {
  .back-link { display: inline-flex; }
}

.team-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 52ch;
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
.team :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.invite-form {
  display: grid;
  grid-template-columns: 1fr 160px auto;
  gap: var(--space-3);
  align-items: end;
}

.member-list,
.invite-list {
  list-style: none;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.member-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.member-row:last-child { border-bottom: none; }
.member-main { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.member-name {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-display);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
}
.member-you {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  padding: 1px var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--surface-sunken);
}
.member-email { font: var(--text-body-sm); color: var(--text-muted); }
.member-role { flex-shrink: 0; min-width: 120px; display: flex; align-items: center; gap: var(--space-2); justify-content: flex-end; }
.member-remove { color: var(--text-muted); }
.member-remove:hover { color: var(--red-500); }

.invite-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.invite-row:last-child { border-bottom: none; }
.invite-main { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
.invite-email { font-weight: var(--fw-medium); color: var(--text-strong); overflow-wrap: anywhere; }
.invite-meta { display: flex; gap: var(--space-2); }
.invite-actions { display: flex; gap: var(--space-2); align-items: center; flex-shrink: 0; }

.title-spacer { flex: 1; }
.contact-reach { font: var(--text-body-sm); color: var(--text-muted); overflow-wrap: anywhere; }
.contact-form { display: flex; flex-direction: column; gap: var(--space-4); }
.contact-form-actions { display: flex; justify-content: flex-end; gap: var(--space-2); }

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
  .invite-form { grid-template-columns: 1fr; }
  .member-role { min-width: 0; }
}
</style>
