<script setup lang="ts">
import { computed } from 'vue'

import Badge from './Badge.vue'
import type { BadgeTone } from './Badge.vue'

export type ActionStatus = 'pending' | 'assigned' | 'done'

const props = defineProps<{ status: ActionStatus }>()

// Action statuses map to design-system tones (spec §10)
const TONE: Record<ActionStatus, BadgeTone> = {
  pending: 'warning',
  assigned: 'accent',
  done: 'success',
}
const LABEL: Record<ActionStatus, string> = {
  pending: 'Pending',
  assigned: 'Assigned',
  done: 'Done',
}

const tone = computed(() => TONE[props.status])
const label = computed(() => LABEL[props.status])
</script>

<template>
  <Badge :tone="tone" dot>{{ label }}</Badge>
</template>
