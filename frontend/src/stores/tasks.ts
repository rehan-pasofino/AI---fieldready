import { defineStore } from 'pinia'
import { ref } from 'vue'

import { apiGet } from '../lib/api'

interface TaskStats {
  open: number
  overdue: number
  done: number
}

/** Shared count of open items assigned to me — powers the sidebar badge. */
export const useTasksStore = defineStore('tasks', () => {
  const openAssignedCount = ref(0)

  async function refresh(): Promise<void> {
    // The paging-independent aggregate — the list itself is paginated now,
    // so counting its rows would cap the badge at one page.
    const res = await apiGet<TaskStats>('/api/action-items/stats?scope=to_me')
    openAssignedCount.value = res.data?.open ?? 0
  }

  function reset(): void {
    openAssignedCount.value = 0
  }

  return { openAssignedCount, refresh, reset }
})
