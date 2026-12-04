<script setup lang="ts">
import { ChevronRight, MessagesSquare, Mic, Search } from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '../stores/auth'
import { useTasksStore } from '../stores/tasks'

import AppLayout from '../components/layout/AppLayout.vue'
import AppBanner from '../components/ui/AppBanner.vue'
import AppButton from '../components/ui/AppButton.vue'
import Badge from '../components/ui/Badge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import MetricCard from '../components/ui/MetricCard.vue'
import Skeleton from '../components/ui/Skeleton.vue'
import UserAvatar from '../components/ui/UserAvatar.vue'
import { apiGet } from '../lib/api'

interface MeetingSummary {
  id: string
  title: string
  date: string
  duration: string
  participants: string
  has_summary: boolean
  open_action_items: number
  created_at: string
  meeting_date: string | null
  summary_preview: string | null
  host: string | null
}

interface Stats {
  open_items: number
  meetings_with_open: number
  total: number
  week_counts: number[]
}

const PAGE_SIZE = 20

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const tasksStore = useTasksStore()
const meetings = ref<MeetingSummary[]>([])
const total = ref(0)
const stats = ref<Stats | null>(null)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref<string | null>(null)

const searchQuery = computed(() => (route.query.q as string | undefined)?.trim() ?? '')

// Search moved out of the topbar (2026-08-25) — it lives with the list it
// filters. The URL (?q=) stays the state; the input just writes it.
const searchDraft = ref((route.query.q as string | undefined) ?? '')
function submitSearch() {
  const q = searchDraft.value.trim()
  const query = { ...route.query }
  if (q) query.q = q
  else delete query.q
  router.replace({ query })
}
function clearSearch() {
  searchDraft.value = ''
  submitSearch()
}

// ?days=N narrows the list to recent meetings (the clickable this-week tile)
const daysFilter = computed<number | null>(() => {
  const n = Number(route.query.days)
  return Number.isInteger(n) && n >= 1 && n <= 90 ? n : null
})
function clearDays() {
  const query = { ...route.query }
  delete query.days
  router.replace({ query })
}

// Admins get an org-wide "All meetings" view next to their own; ?tab= is the
// state (URL-shareable). Admins default to All; members are always "mine".
const scope = computed<'all' | 'mine'>(() => {
  if (!auth.isAdmin) return 'mine'
  return route.query.tab === 'mine' ? 'mine' : 'all'
})

function setTab(tab: 'all' | 'mine') {
  if (tab === scope.value) return
  router.replace({ query: { ...route.query, tab } })
}

/** Fetch a page of meetings from the server. reset=true starts a fresh list. */
async function loadPage(reset: boolean) {
  if (reset) {
    loading.value = true
    error.value = null
  } else {
    loadingMore.value = true
  }
  const offset = reset ? 0 : meetings.value.length
  const params = new URLSearchParams({
    limit: String(PAGE_SIZE),
    offset: String(offset),
    scope: scope.value,
  })
  if (searchQuery.value) params.set('q', searchQuery.value)
  if (daysFilter.value) params.set('days', String(daysFilter.value))

  const res = await apiGet<MeetingSummary[]>(`/api/meetings?${params.toString()}`)
  if (!res.success) {
    if (reset) error.value = res.error ?? 'Could not load your meetings.'
  } else {
    const page = res.data ?? []
    meetings.value = reset ? page : [...meetings.value, ...page]
    total.value = res.meta?.total ?? meetings.value.length
  }
  loading.value = false
  loadingMore.value = false
}

async function loadStats() {
  const res = await apiGet<Stats>(`/api/meetings/stats?scope=${scope.value}`)
  if (res.success && res.data) stats.value = res.data
}

onMounted(() => {
  loadStats()
  loadPage(true)
  void tasksStore.refresh()
})

// Topbar search pushes ?q= — re-query the server (client can't filter unloaded pages).
watch(searchQuery, () => loadPage(true))
watch(daysFilter, () => loadPage(true))
// Tab switch re-scopes both the list and the stat tiles.
watch(scope, () => {
  loadStats()
  loadPage(true)
})

const hasMore = computed(() => meetings.value.length < total.value)

// Tiles are driven by the paging-independent stats aggregate.
const openItems = computed(() => stats.value?.open_items ?? 0)
const heroLabel = computed(() =>
  scope.value === 'all' ? 'Open items across the organization' : 'Open items across your meetings',
)
const myOpenTasks = computed(() => tasksStore.openAssignedCount)
// Every stat is a door: the hero lands on the items behind the number.
const heroLink = computed(() =>
  scope.value === 'all' ? '/tasks?tab=org&status=open' : '/tasks?tab=meetings&status=open',
)
const meetingsWithOpen = computed(() => stats.value?.meetings_with_open ?? 0)
const weekTotal = computed(() =>
  (stats.value?.week_counts ?? []).reduce((sum, n) => sum + n, 0),
)

function participantList(raw: string): string[] {
  return raw
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)
}
/** Meeting state drives the leading-icon accent so the list scans by color. */
function meetingState(m: MeetingSummary): 'pending' | 'open' | 'done' {
  if (!m.has_summary) return 'pending'
  return m.open_action_items > 0 ? 'open' : 'done'
}
</script>

<template>
  <AppLayout>
    <div class="dashboard">
      <!-- Bento: a hero stat + two supporting tiles -->
      <div class="bento">
        <RouterLink :to="heroLink" class="hero rise" style="--i: 0" aria-label="See the open items behind this number">
          <img src="/brand/graphics/bg-motif.svg" alt="" class="hero-motif" aria-hidden="true" />
          <p class="label hero-label">{{ heroLabel }}</p>
          <p class="hero-value">{{ openItems }}</p>
          <p class="hero-caption">
            across {{ meetingsWithOpen }} meeting{{ meetingsWithOpen === 1 ? '' : 's' }}
          </p>
        </RouterLink>
        <div class="bento-side">
          <RouterLink to="/tasks?tab=to_me&status=open" class="tile-link rise" style="--i: 1">
            <MetricCard label="My open tasks" :value="myOpenTasks" tone="attention" />
          </RouterLink>
          <RouterLink to="/dashboard?days=7" class="tile-link rise" style="--i: 2">
            <MetricCard
              label="Meetings this week"
              :value="weekTotal"
              :spark="stats?.week_counts"
            />
          </RouterLink>
        </div>
      </div>

      <form class="meeting-search" @submit.prevent="submitSearch">
        <Search class="search-icon" aria-hidden="true" />
        <input
          v-model="searchDraft"
          type="search"
          placeholder="Search meetings…"
          aria-label="Search meetings"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="search-clear"
          @click="clearSearch"
        >
          Clear
        </button>
      </form>

      <div class="section-head">
        <p class="label section-label">
          {{
            searchQuery
              ? `Results for “${searchQuery}”`
              : daysFilter
                ? `Meetings from the last ${daysFilter} days`
                : 'Recent meetings'
          }}
          <button v-if="daysFilter" type="button" class="clear-filter" @click="clearDays">
            Show all
          </button>
        </p>
        <RouterLink to="/ask" class="ask-link">
          <MessagesSquare aria-hidden="true" /> Ask about your meetings
        </RouterLink>
        <div v-if="auth.isAdmin" class="scope-tabs" role="group" aria-label="Which meetings to show">
          <button
            type="button"
            class="scope-tab"
            :class="{ 'scope-tab--active': scope === 'all' }"
            :aria-pressed="scope === 'all'"
            @click="setTab('all')"
          >
            All meetings
          </button>
          <button
            type="button"
            class="scope-tab"
            :class="{ 'scope-tab--active': scope === 'mine' }"
            :aria-pressed="scope === 'mine'"
            @click="setTab('mine')"
          >
            My meetings
          </button>
        </div>
      </div>

      <!-- Loading skeletons -->
      <ul v-if="loading" class="meeting-list" aria-hidden="true">
        <li v-for="n in 3" :key="n" class="meeting-row meeting-row--skeleton">
          <Skeleton width="40px" height="40px" radius="var(--radius-md)" />
          <div class="skeleton-text">
            <Skeleton width="55%" height="0.9rem" />
            <Skeleton width="35%" height="0.75rem" />
          </div>
        </li>
      </ul>

      <AppBanner v-else-if="error" tone="error">{{ error }}</AppBanner>

      <p v-else-if="meetings.length === 0 && searchQuery" class="muted">
        No meetings match “{{ searchQuery }}”.
      </p>

      <EmptyState v-else-if="meetings.length === 0" title="No meetings yet">
        Connect your Fireflies account in
        <RouterLink to="/settings">Settings</RouterLink> — new meetings appear here
        automatically once transcribed.
      </EmptyState>

      <template v-else>
      <ul class="meeting-list">
        <li v-for="(meeting, i) in meetings" :key="meeting.id" class="rise" :style="{ '--i': i }">
          <RouterLink :to="`/meetings/${meeting.id}`" class="meeting-row">
            <span class="meeting-icon" :class="`meeting-icon--${meetingState(meeting)}`" aria-hidden="true">
              <Mic />
            </span>
            <span class="meeting-text">
              <span class="meeting-title">{{ meeting.title }}</span>
              <span class="meeting-meta">
                {{ meeting.date }} · {{ meeting.duration }}<template v-if="meeting.host"> · {{ meeting.host }}</template>
              </span>
              <span v-if="meeting.summary_preview" class="meeting-preview">{{ meeting.summary_preview }}</span>
            </span>
            <span
              v-if="participantList(meeting.participants).length"
              class="avatar-stack"
              :aria-label="`${participantList(meeting.participants).length} participants`"
            >
              <UserAvatar
                v-for="p in participantList(meeting.participants).slice(0, 3)"
                :key="p"
                :name="p"
                size="sm"
                tone="navy"
              />
              <span
                v-if="participantList(meeting.participants).length > 3"
                class="avatar-more"
              >+{{ participantList(meeting.participants).length - 3 }}</span>
            </span>
            <Badge v-if="meeting.open_action_items" tone="warning">
              {{ meeting.open_action_items }} open
            </Badge>
            <Badge v-else-if="!meeting.has_summary" tone="neutral">Not analyzed</Badge>
            <ChevronRight class="meeting-chevron" aria-hidden="true" />
          </RouterLink>
        </li>
      </ul>

      <div v-if="hasMore" class="load-more">
        <AppButton variant="secondary" :loading="loadingMore" @click="loadPage(false)">
          Load more
        </AppButton>
        <p class="load-more-count">Showing {{ meetings.length }} of {{ total }}</p>
      </div>
      </template>
    </div>
  </AppLayout>
</template>

<style scoped>
.dashboard {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

.page-title {
  font: var(--text-h2);
}

/* Bento */
.bento {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: var(--space-4);
}
.bento-side {
  display: grid;
  grid-template-rows: 1fr 1fr;
  gap: var(--space-3);
}

.hero {
  text-decoration: none;
  transition: box-shadow var(--dur-normal) var(--ease-standard), transform var(--dur-normal) var(--ease-standard);
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-8);
  border-radius: var(--radius-xl);
  background: var(--navy-900);
  color: var(--text-on-navy);
  box-shadow: var(--shadow-md);
}
.hero:hover { box-shadow: var(--shadow-lg); transform: translateY(-2px); }

.tile-link { display: block; text-decoration: none; }
.tile-link > * { height: 100%; }
.tile-link:hover :deep(.metric-card),
.tile-link:hover > * { box-shadow: var(--shadow-md); }

.clear-filter {
  margin-left: var(--space-2);
  border: none;
  background: transparent;
  color: var(--orange-600, var(--orange-500));
  font: var(--fw-semibold) var(--fs-xs) var(--font-body);
  cursor: pointer;
  text-transform: none;
  letter-spacing: normal;
}
.clear-filter:hover { text-decoration: underline; }

.ask-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font: var(--fw-semibold) var(--fs-sm) var(--font-body);
  color: var(--orange-600, var(--orange-500));
  text-decoration: none;
  margin-left: auto;
}
.ask-link:hover { text-decoration: underline; }
.ask-link svg { width: 16px; height: 16px; }
.section-head .scope-tabs { margin-left: 0; }

.hero-motif {
  position: absolute;
  right: -10%;
  bottom: -30%;
  width: 60%;
  opacity: 0.08;
  pointer-events: none;
}
.hero-label { color: var(--text-on-navy-muted); }
.hero-value {
  font-family: var(--font-display);
  font-size: var(--fs-5xl);
  font-weight: var(--fw-bold);
  line-height: 1;
  color: var(--white);
  font-variant-numeric: tabular-nums;
}
.hero-caption { color: var(--text-on-navy-muted); font: var(--text-body-sm); }

.meeting-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 420px;
  padding: var(--space-2) var(--space-4);
  margin-top: var(--space-5);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  transition: border-color var(--dur-fast) var(--ease-standard);
}
.meeting-search:focus-within {
  border-color: var(--orange-500);
}
.search-icon {
  width: 18px;
  height: 18px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.meeting-search input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  font: var(--fw-regular) var(--fs-sm) var(--font-body);
  color: var(--text-strong);
  outline: none;
}
.meeting-search input::placeholder {
  color: var(--text-muted);
}
.search-clear {
  border: none;
  background: none;
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  cursor: pointer;
}
.search-clear:hover {
  color: var(--text-strong);
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-top: var(--space-2);
}

/* Admin scope switch — a segmented control, not navigation tabs */
.scope-tabs {
  display: inline-flex;
  padding: var(--space-1);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
}
.scope-tab {
  border: none;
  background: transparent;
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-pill);
  font: var(--fw-medium) var(--fs-sm) var(--font-body);
  color: var(--text-muted);
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-standard),
    color var(--dur-fast) var(--ease-standard);
}
.scope-tab:hover {
  color: var(--text-strong);
}
.scope-tab--active {
  background: var(--surface-card);
  color: var(--text-strong);
  font-weight: var(--fw-semibold);
  box-shadow: var(--shadow-xs);
}

.muted {
  color: var(--text-muted);
}

/* Meeting list */
.meeting-list {
  list-style: none;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.meeting-row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: var(--space-4) var(--space-5);
  box-shadow: var(--shadow-xs);
  color: var(--text-body);
  transition:
    box-shadow var(--dur-normal) var(--ease-standard),
    transform var(--dur-normal) var(--ease-standard);
}
.meeting-row:hover {
  box-shadow: var(--shadow-md);
  transform: translateY(-2px);
  color: var(--text-body);
}
.meeting-row--skeleton { pointer-events: none; }
.skeleton-text { display: flex; flex-direction: column; gap: var(--space-2); flex: 1; }

.meeting-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-10);
  height: var(--space-10);
  border-radius: var(--radius-md);
  flex-shrink: 0;
}
.meeting-icon--open { background: var(--orange-050); color: var(--orange-500); }
.meeting-icon--done { background: var(--green-100); color: var(--green-500); }
.meeting-icon--pending { background: var(--neutral-100); color: var(--text-muted); }
.meeting-icon svg { width: 20px; height: 20px; }

.meeting-text {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  flex: 1;
  min-width: 0;
}
.meeting-title {
  font-family: var(--font-display);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.meeting-meta {
  font: var(--text-body-sm);
  color: var(--text-muted);
}
.meeting-preview {
  font: var(--text-body-sm);
  color: var(--text-muted);
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.avatar-stack { display: inline-flex; align-items: center; flex-shrink: 0; }
.avatar-stack > :deep(.avatar) {
  margin-left: -8px;
  box-shadow: 0 0 0 2px var(--surface-card);
}
.avatar-stack > :deep(.avatar):first-child { margin-left: 0; }
.avatar-more {
  margin-left: -8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-pill);
  background: var(--neutral-100);
  color: var(--text-muted);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-semibold);
  box-shadow: 0 0 0 2px var(--surface-card);
}

.meeting-chevron {
  width: 18px;
  height: 18px;
  color: var(--text-faint);
  flex-shrink: 0;
}

.load-more {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.load-more-count {
  font: var(--text-body-sm);
  color: var(--text-muted);
}

/* Entrance stagger — neutralized under reduced-motion (base.css) */
.rise {
  animation: rise var(--dur-normal) var(--ease-out) backwards;
  animation-delay: calc(var(--i, 0) * 45ms);
}
@keyframes rise {
  from { opacity: 0; transform: translateY(10px); }
  to { opacity: 1; transform: translateY(0); }
}

@media (max-width: 767px) {
  .bento { grid-template-columns: 1fr; }
  .avatar-stack { display: none; }
  .meeting-row {
    flex-wrap: wrap;
  }
  .meeting-text {
    flex: 1 1 60%;
    min-width: 140px;
  }
  .meeting-chevron {
    display: none;
  }
}
</style>
