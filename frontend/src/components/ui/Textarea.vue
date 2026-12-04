<script setup lang="ts">
import { computed, nextTick, onMounted, ref, useId, watch } from 'vue'

// Multi-line field mirroring AppInput's label/hint/error structure, with
// optional auto-grow (the SOP composer needs it). inheritAttrs is false so the
// consumer's @keydown / aria-label / etc. land on the <textarea>, not the
// wrapper.
interface TextareaProps {
  label?: string
  hint?: string
  error?: string
  rows?: number
  placeholder?: string
  disabled?: boolean
  required?: boolean
  autoGrow?: boolean
  /** px cap when autoGrow is on; content beyond this scrolls internally. */
  maxHeight?: number
}

const props = withDefaults(defineProps<TextareaProps>(), {
  rows: 4,
  disabled: false,
  required: false,
  autoGrow: false,
})

defineOptions({ inheritAttrs: false })

const model = defineModel<string>({ default: '' })
const el = ref<HTMLTextAreaElement | null>(null)
const fieldId = useId()
const describedBy = computed(() => (props.hint || props.error ? `${fieldId}-desc` : undefined))

function resize() {
  const node = el.value
  if (!node || !props.autoGrow) return
  node.style.height = 'auto'
  const next = props.maxHeight ? Math.min(node.scrollHeight, props.maxHeight) : node.scrollHeight
  node.style.height = `${next}px`
}

// Re-grow on typing and shrink back when the value is cleared programmatically.
watch(model, () => void nextTick(resize))
onMounted(resize)

defineExpose({
  focus: () => el.value?.focus(),
  el,
})
</script>

<template>
  <div class="field">
    <label v-if="label" :for="fieldId" class="field-label">
      {{ label }}<span v-if="required" class="field-req"> *</span>
    </label>
    <textarea
      :id="fieldId"
      ref="el"
      v-model="model"
      class="field-textarea"
      :class="{ 'field-textarea--error': error, 'field-textarea--grow': autoGrow }"
      :rows="rows"
      :placeholder="placeholder"
      :required="required"
      :disabled="disabled"
      :aria-describedby="describedBy"
      :style="autoGrow && maxHeight ? { maxHeight: `${maxHeight}px` } : undefined"
      v-bind="$attrs"
      @input="resize"
    />
    <span
      v-if="hint || error"
      :id="`${fieldId}-desc`"
      class="field-desc"
      :class="{ 'field-desc--error': error }"
    >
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

.field-textarea {
  width: 100%;
  min-width: 0;
  padding: 10px var(--space-3);
  background: var(--white);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  font: var(--fw-regular) var(--fs-md) var(--font-body);
  line-height: 1.4;
  color: var(--text-strong);
  resize: vertical;
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    box-shadow var(--dur-fast) var(--ease-standard);
}
.field-textarea::placeholder {
  color: var(--text-faint);
}
.field-textarea:focus-visible {
  outline: none;
  border-color: var(--orange-500);
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
.field-textarea:disabled {
  background: var(--neutral-100);
  opacity: 0.6;
  cursor: not-allowed;
}
.field-textarea--error {
  border-color: var(--red-500);
}
/* Auto-grow variant: fixed min line, no manual resize handle, internal scroll. */
.field-textarea--grow {
  min-height: var(--control-md);
  resize: none;
  overflow-y: auto;
}

.field-desc {
  font: var(--text-caption);
  color: var(--text-muted);
}
.field-desc--error {
  color: var(--red-500);
}
</style>
