<script setup lang="ts">
import { computed, ref, type Component } from 'vue'

import AppButton from '../ui/AppButton.vue'
import Badge from '../ui/Badge.vue'
import type { WcrTaskLine } from '../../lib/wcr'

const props = defineProps<{
  title: string
  icon: Component
  badge: string
  sub?: string
  lines: WcrTaskLine[]
  placeholder: string
}>()

const emit = defineEmits<{
  toggle: [index: number, checked: boolean]
  remove: [index: number]
  add: [text: string]
}>()

const draft = ref('')
const visible = computed(() =>
  props.lines.map((l, i) => ({ l, i })).filter(({ l }) => !l.removed),
)

function submit() {
  const text = draft.value.trim()
  if (!text) return
  emit('add', text)
  draft.value = ''
}
</script>

<template>
  <section>
    <h2 class="card-title">
      <component :is="icon" class="title-ic" aria-hidden="true" />
      {{ title }}
      <Badge tone="info" size="sm">{{ badge }}</Badge>
    </h2>
    <p v-if="sub" class="card-sub">{{ sub }}</p>
    <ul class="lines">
      <li v-for="{ l, i } in visible" :key="`${l.source}-${i}`" class="line">
        <input
          type="checkbox"
        :checked="l.checked !== false"
          :aria-label="`Include ${l.text}`"
          @change="emit('toggle', i, ($event.target as HTMLInputElement).checked)"
        />
        <span class="line-text">
          {{ l.text }}
          <span class="line-detail" :class="{ 'line-detail--user': l.source === 'user' }">
            {{ l.source === 'user' ? 'added by you' : l.detail }}
          </span>
        </span>
        <AppButton variant="ghost" size="sm" :aria-label="`Remove ${l.text}`" @click="emit('remove', i)">
          ×
        </AppButton>
      </li>
      <li v-if="visible.length === 0" class="lines-empty">
        Nothing in this window from the schedule.
      </li>
    </ul>
    <form class="add-row" @submit.prevent="submit">
      <input
        v-model="draft"
        type="text"
        class="add-input"
        :placeholder="placeholder"
        :aria-label="`Add to ${title}`"
      />
      <AppButton variant="ghost" size="sm" type="submit">+ Add</AppButton>
    </form>
  </section>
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
.lines {
  list-style: none;
  margin-top: var(--space-2);
}
.line {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.line:last-child {
  border-bottom: none;
}
.line input[type='checkbox'] {
  width: 17px;
  height: 17px;
  margin-top: 2px;
  accent-color: var(--orange-500);
  flex: none;
}
.line-text {
  flex: 1;
  font: var(--text-body);
  min-width: 0;
}
.line-detail {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-left: var(--space-2);
}
.line-detail--user {
  color: var(--orange-600);
  font-weight: var(--fw-semibold);
}
.lines-empty {
  font: var(--text-caption);
  color: var(--text-muted);
  padding: var(--space-2) 0;
}
.add-row {
  display: flex;
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.add-input {
  flex: 1;
  min-width: 0;
  font: var(--text-body);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  padding: var(--space-2) var(--space-3);
}
.add-input:focus {
  outline: none;
  border-color: var(--orange-500);
}
</style>
