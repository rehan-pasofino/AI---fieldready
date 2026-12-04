import { defineStore } from 'pinia'
import { ref } from 'vue'

/** Cross-component UI chrome state. `titleOverride` lets a view show a dynamic
 *  name in the topbar (e.g. a meeting's title) in place of its static route
 *  meta.title. Views set it on load and clear it on unmount. */
export const useUiStore = defineStore('ui', () => {
  const titleOverride = ref<string | null>(null)
  function setTitle(t: string | null) {
    titleOverride.value = t
  }
  return { titleOverride, setTitle }
})
