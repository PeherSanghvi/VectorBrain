<template>
  <div class="empty" role="status">
    <div class="empty-icon" aria-hidden="true"><AppIcon v-if="icon" :name="icon" :size="34" /></div>
    <h3>{{ title }}</h3>
    <p class="muted">{{ message }}</p>
    <slot />
  </div>
</template>
<script setup lang="ts">
import AppIcon from './AppIcon.vue'
withDefaults(defineProps<{ title: string; message: string; icon?: string }>(), { icon: 'file' })
</script>
<style scoped>
.empty { text-align: center; padding: 32px 16px; color: var(--text); }
.empty-icon { color: var(--accent); display: flex; justify-content: center; margin-bottom: 2px; }
.empty h3 { margin: 8px 0 4px; }
.empty p { margin: 0 0 12px; }
</style>
