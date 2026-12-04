import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { apiGet, apiPost } from '../lib/api'

export interface NotificationItem {
  id: string
  type: string
  message: string
  link: string | null
  is_read: boolean
  created_at: string
}

const POLL_INTERVAL_MS = 60_000

/** In-app notification center — reads the rows every notify() call persists. */
export const useNotificationsStore = defineStore('notifications', () => {
  const items = ref<NotificationItem[]>([])
  const unreadCount = ref(0)
  let timer: ReturnType<typeof setInterval> | null = null

  const hasUnread = computed(() => unreadCount.value > 0)

  async function fetchAll(): Promise<void> {
    const [list, count] = await Promise.all([
      apiGet<NotificationItem[]>('/api/notifications?limit=20'),
      apiGet<{ count: number }>('/api/notifications/unread-count'),
    ])
    if (list.data) items.value = list.data
    if (count.data) unreadCount.value = count.data.count
  }

  async function markRead(id: string): Promise<void> {
    const target = items.value.find((n) => n.id === id)
    if (!target || target.is_read) return
    // Optimistic — reflect immediately, reconcile on failure
    target.is_read = true
    unreadCount.value = Math.max(0, unreadCount.value - 1)
    const res = await apiPost(`/api/notifications/${id}/read`)
    if (!res.success) await fetchAll()
  }

  async function markAllRead(): Promise<void> {
    if (unreadCount.value === 0) return
    items.value = items.value.map((n) => ({ ...n, is_read: true }))
    unreadCount.value = 0
    const res = await apiPost('/api/notifications/read-all')
    if (!res.success) await fetchAll()
  }

  function startPolling(): void {
    if (timer) return
    void fetchAll()
    timer = setInterval(() => void fetchAll(), POLL_INTERVAL_MS)
  }

  function stopPolling(): void {
    if (timer) clearInterval(timer)
    timer = null
    items.value = []
    unreadCount.value = 0
  }

  return { items, unreadCount, hasUnread, fetchAll, markRead, markAllRead, startPolling, stopPolling }
})
