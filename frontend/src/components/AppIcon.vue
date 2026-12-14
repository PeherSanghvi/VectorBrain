<template>
  <svg
    :class="['app-icon', `icon-${name}`]"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
    v-html="glyph"
  />
</template>
<script setup lang="ts">
/**
 * Inline stroke icon set (no icon-font, no emoji): thin 24x24 line icons
 * drawn with currentColor so they follow the theme automatically.
 * The `brain` glyph doubles as the product logo mark.
 */
import { computed } from 'vue'

const GLYPHS: Record<string, string> = {
  // Two-lobed brain: symmetric outline, central fissure, two folds per lobe.
  brain:
    '<path d="M12 5.2C10.9 3.9 8.6 3.8 7.4 5.1C5.7 4.9 4.2 6.3 4.4 8C3.2 9 3 10.8 3.9 12.1C3 13.5 3.4 15.4 4.8 16.2C4.7 17.9 6.1 19.3 7.8 19.2C8.8 20.3 10.7 20.4 12 19.4C13.3 20.4 15.2 20.3 16.2 19.2C17.9 19.3 19.3 17.9 19.2 16.2C20.6 15.4 21 13.5 20.1 12.1C21 10.8 20.8 9 19.6 8C19.8 6.3 18.3 4.9 16.6 5.1C15.4 3.8 13.1 3.9 12 5.2Z"/>' +
    '<path d="M12 5.4C11.35 9.4 11.35 15.2 12 19.2"/>' +
    '<path d="M6.2 9C7.5 8.5 8.4 9.6 7.7 10.7"/>' +
    '<path d="M5.6 13.3C6.9 12.9 7.7 14 6.9 15"/>' +
    '<path d="M17.8 9C16.5 8.5 15.6 9.6 16.3 10.7"/>' +
    '<path d="M18.4 13.3C17.1 12.9 16.3 14 17.1 15"/>',
  user: '<circle cx="12" cy="8" r="3.6"/><path d="M5.5 19.5a6.5 6.5 0 0 1 13 0"/>',
  settings:
    '<path d="M4 7h9"/><circle cx="15" cy="7" r="2"/><path d="M17 7h3"/>' +
    '<path d="M4 12h2"/><circle cx="8" cy="12" r="2"/><path d="M10 12h10"/>' +
    '<path d="M4 18h10"/><circle cx="16" cy="18" r="2"/><path d="M18 18h2"/>',
  x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  plus: '<path d="M12 5.5v13M5.5 12h13"/>',
  pencil:
    '<path d="M4 20l1.2-4.2L16.5 4.5a2.05 2.05 0 0 1 3 3L8.2 18.8L4 20Z"/>' +
    '<path d="M13.5 7.5l3 3"/>',
  trash:
    '<path d="M4.5 7h15"/>' +
    '<path d="M9.5 7V5.5A1.5 1.5 0 0 1 11 4h2a1.5 1.5 0 0 1 1.5 1.5V7"/>' +
    '<path d="M6.8 7l.7 11.6a1.9 1.9 0 0 0 1.9 1.8h5.2a1.9 1.9 0 0 0 1.9-1.8L17.2 7"/>' +
    '<path d="M10.2 11v5.5M13.8 11v5.5"/>',
  sun:
    '<circle cx="12" cy="12" r="4"/>' +
    '<path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/>',
  moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79Z"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5.5 14.5H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h7.5a2 2 0 0 1 2 2v.5"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  file:
    '<path d="M13.5 3.5H7a1.8 1.8 0 0 0-1.8 1.8v13.4A1.8 1.8 0 0 0 7 20.5h10a1.8 1.8 0 0 0 1.8-1.8V8.8Z"/>' +
    '<path d="M13.5 3.5v5.3h5.3"/><path d="M9 13h6M9 16.5h4"/>',
  library:
    '<path d="M4.5 4.5v15"/><path d="M8.5 6.5v13"/><path d="M12.5 6v13.5"/><path d="m15.5 5.5 4.3 13.7"/>',
}

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 16 })
const glyph = computed(() => GLYPHS[props.name] ?? GLYPHS.file)
</script>
<style scoped>
.app-icon { display: inline-block; vertical-align: -0.18em; flex-shrink: 0; }
</style>
