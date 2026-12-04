<script setup lang="ts">
import { ChevronDown } from 'lucide-vue-next'
import { nextTick, ref, useId, watch } from 'vue'

interface Option {
  value: string
  label: string
}

interface AppSelectProps {
  label?: string
  options: Option[]
  placeholder?: string
  size?: 'sm' | 'md'
  disabled?: boolean
}

const props = withDefaults(defineProps<AppSelectProps>(), {
  size: 'md',
  disabled: false,
})

const model = defineModel<string>({ default: '' })
const selectId = useId()
const selectEl = ref<HTMLSelectElement | null>(null)

// "Action select" consumers (e.g. the assignee picker) bind a constant
// model-value="" and act on the update event — the DOM must always snap back
// to the bound value afterwards or the picked option stays selected and can
// never fire another change event (browsers don't emit change when you
// re-pick the current option; bit us twice: filtered-out options drifting to
// a neighbor, and the "New external contact…" sentinel sticking after a
// canceled dialog). Explicit :value + @change instead of v-model keeps us
// out of vModelSelect's mid-assign reset suppression entirely.
function onChange(event: Event) {
  const el = event.target as HTMLSelectElement
  model.value = el.value
  void nextTick(() => {
    if (el.value !== model.value) el.value = model.value
  })
}

// The browser also moves the DOM selection silently when the currently
// selected option is REMOVED from the list (no change event at all) —
// re-assert the bound value whenever the options change underneath us.
watch(
  () => props.options,
  async () => {
    await nextTick()
    const el = selectEl.value
    if (el && el.value !== model.value) el.value = model.value
  }
)
</script>

<template>
  <div class="field">
    <label v-if="label" :for="selectId" class="field-label">{{ label }}</label>
    <div class="select-control" :class="[`select-control--${size}`, { 'select-control--disabled': disabled }]">
      <select :id="selectId" ref="selectEl" :value="model" :disabled="disabled" @change="onChange">
        <option v-if="placeholder" value="" disabled>{{ placeholder }}</option>
        <option v-for="opt in options" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
      </select>
      <ChevronDown class="select-chevron" aria-hidden="true" />
    </div>
  </div>
</template>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-label {
  font: var(--text-label);
  color: var(--text-strong);
}

.select-control {
  position: relative;
  display: flex;
  align-items: center;
  background: var(--white);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    box-shadow var(--dur-fast) var(--ease-standard);
}
.select-control:focus-within {
  border-color: var(--orange-500);
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
.select-control--disabled {
  background: var(--neutral-100);
  opacity: 0.6;
}

.select-control select {
  appearance: none;
  flex: 1;
  min-width: 0;
  height: var(--control-md);
  padding: 0 var(--space-8) 0 var(--space-3);
  border: none;
  outline: none;
  background: transparent;
  font: var(--fw-medium) var(--fs-sm) var(--font-ui);
  color: var(--text-strong);
  cursor: pointer;
}
.select-control--sm select {
  height: var(--control-sm);
}

.select-chevron {
  position: absolute;
  right: var(--space-3);
  width: 16px;
  height: 16px;
  color: var(--text-muted);
  pointer-events: none;
}
</style>
