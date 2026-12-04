<script setup lang="ts">
import { computed } from 'vue'

interface MetricCardProps {
  label: string
  value: string | number
  /** color encodes meaning: neutral=navy, attention=orange, done=green */
  tone?: 'neutral' | 'attention' | 'done'
  /** optional inline sparkline series (e.g. meetings per day) */
  spark?: number[]
}

const props = withDefaults(defineProps<MetricCardProps>(), { tone: 'neutral' })

// Build a normalized polyline for the sparkline in a 100x28 viewBox
const sparkPoints = computed(() => {
  const s = props.spark
  if (!s || s.length < 2) return ''
  const max = Math.max(...s, 1)
  const stepX = 100 / (s.length - 1)
  return s.map((v, i) => `${(i * stepX).toFixed(1)},${(26 - (v / max) * 24).toFixed(1)}`).join(' ')
})
</script>

<template>
  <div class="metric">
    <span class="metric-label">{{ label }}</span>
    <div class="metric-row">
      <span class="metric-value" :class="`metric-value--${tone}`">{{ value }}</span>
      <svg
        v-if="sparkPoints"
        class="metric-spark"
        viewBox="0 0 100 28"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <polyline :points="sparkPoints" fill="none" :class="`spark--${tone}`" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
.metric {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: var(--space-5) var(--space-6);
  box-shadow: var(--shadow-xs);
}

.metric-label {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  text-transform: uppercase;
  letter-spacing: var(--ls-wide);
  color: var(--text-muted);
}

.metric-row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-3);
}

.metric-value {
  font-family: var(--font-display);
  font-size: var(--fs-2xl);
  font-weight: var(--fw-bold);
  line-height: var(--lh-tight);
  font-variant-numeric: tabular-nums;
}

.metric-value--neutral { color: var(--text-strong); }
.metric-value--attention { color: var(--orange-500); }
.metric-value--done { color: var(--green-500); }

.metric-spark {
  width: 84px;
  height: 28px;
  flex-shrink: 0;
}
.metric-spark polyline {
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
.spark--neutral { stroke: var(--navy-500); }
.spark--attention { stroke: var(--orange-500); }
.spark--done { stroke: var(--green-500); }
</style>
