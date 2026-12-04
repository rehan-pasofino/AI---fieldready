<script setup lang="ts">
// Tabs — horizontal section switcher with an orange active underline and
// optional count badges. Ported from the aicg-design skill contract
// (components/navigation/Tabs.jsx); controlled via v-model. Real tablist
// semantics: roving tabindex + Left/Right arrow keys, aria-selected, and
// stable tab/panel id pairs derived from `idBase` (panels should set
// :id="`${idBase}-panel-${item.id}`" + aria-labelledby the tab id).
import { useId } from 'vue'

export interface TabItem {
  id: string
  label: string
  badge?: number
}

const props = withDefaults(
  defineProps<{
    items: TabItem[]
    /** Prefix for tab/panel element ids (stable hooks for tests); defaults to a generated id. */
    idBase?: string
    /** aria-label for the tablist. */
    label?: string
  }>(),
  { idBase: undefined, label: 'Sections' },
)

const model = defineModel<string>({ required: true })
const uid = useId()
const base = () => props.idBase ?? uid

function tabId(id: string): string {
  return `${base()}-tab-${id}`
}
function panelId(id: string): string {
  return `${base()}-panel-${id}`
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  const ids = props.items.map((i) => i.id)
  const current = ids.indexOf(model.value)
  const delta = event.key === 'ArrowRight' ? 1 : -1
  const next = ids[(current + delta + ids.length) % ids.length]
  model.value = next
  document.getElementById(tabId(next))?.focus()
}
</script>

<template>
  <div role="tablist" class="tabs" :aria-label="label" @keydown="onKeydown">
    <button
      v-for="item in items"
      :id="tabId(item.id)"
      :key="item.id"
      type="button"
      role="tab"
      class="tab"
      :class="{ 'tab--active': item.id === model }"
      :aria-selected="item.id === model"
      :aria-controls="panelId(item.id)"
      :tabindex="item.id === model ? 0 : -1"
      @click="model = item.id"
    >
      {{ item.label }}
      <span v-if="item.badge != null" class="tab-badge">{{ item.badge }}</span>
      <span class="tab-underline" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--border-subtle);
}

.tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 10px 14px;
  border: none;
  background: transparent;
  cursor: pointer;
  font: var(--fw-medium) var(--fs-sm) / 1 var(--font-ui);
  color: var(--text-muted);
  transition: color var(--dur-fast) var(--ease-standard);
}
.tab:hover {
  color: var(--text-strong);
}
.tab--active {
  font-weight: var(--fw-semibold);
  color: var(--navy-900);
}

.tab-badge {
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: var(--radius-pill);
  background: var(--neutral-200);
  color: var(--text-muted);
  font: var(--fw-semibold) var(--fs-3xs) / 18px var(--font-ui);
  text-align: center;
}
.tab--active .tab-badge {
  background: var(--orange-500);
  color: var(--white);
}

.tab-underline {
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: -1px;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: transparent;
  transition: background var(--dur-fast) var(--ease-standard);
}
.tab--active .tab-underline {
  background: var(--orange-500);
}
</style>
