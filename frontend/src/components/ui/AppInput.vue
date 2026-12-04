<script setup lang="ts">
import { computed, useId } from 'vue'

interface AppInputProps {
  label?: string
  hint?: string
  error?: string
  type?: string
  placeholder?: string
  autocomplete?: string
  required?: boolean
  disabled?: boolean
}

const props = withDefaults(defineProps<AppInputProps>(), {
  type: 'text',
  required: false,
  disabled: false,
})

const model = defineModel<string>({ default: '' })
const inputId = useId()
const describedBy = computed(() => (props.hint || props.error ? `${inputId}-desc` : undefined))
</script>

<template>
  <div class="field">
    <label v-if="label" :for="inputId" class="field-label">
      {{ label }}<span v-if="required" class="field-req"> *</span>
    </label>
    <div class="field-control" :class="{ 'field-control--error': error, 'field-control--disabled': disabled }">
      <span v-if="$slots.leading" class="field-adorn"><slot name="leading" /></span>
      <input
        :id="inputId"
        v-model="model"
        :type="type"
        :placeholder="placeholder"
        :autocomplete="autocomplete"
        :required="required"
        :disabled="disabled"
        :aria-describedby="describedBy"
      />
      <span v-if="$slots.trailing" class="field-adorn"><slot name="trailing" /></span>
    </div>
    <span v-if="hint || error" :id="`${inputId}-desc`" class="field-desc" :class="{ 'field-desc--error': error }">
      {{ error || hint }}
    </span>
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
.field-req {
  color: var(--orange-500);
}

.field-control {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  height: var(--control-md);
  padding: 0 var(--space-3);
  background: var(--white);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    box-shadow var(--dur-fast) var(--ease-standard);
}
.field-control:focus-within {
  border-color: var(--orange-500);
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
.field-control--error {
  border-color: var(--red-500);
}
.field-control--disabled {
  background: var(--neutral-100);
  opacity: 0.6;
}

.field-control input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: none;
  outline: none;
  background: transparent;
  font: var(--fw-regular) var(--fs-md) var(--font-body);
  color: var(--text-strong);
}
.field-control input::placeholder {
  color: var(--text-faint);
}

.field-adorn {
  display: inline-flex;
  color: var(--text-muted);
}
.field-adorn :deep(svg) {
  width: 18px;
  height: 18px;
}

.field-desc {
  font: var(--text-caption);
  color: var(--text-muted);
}
.field-desc--error {
  color: var(--red-500);
}
</style>
