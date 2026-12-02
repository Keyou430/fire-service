<script setup lang="ts">defineProps<{ title: string; html: string }>()</script>
<template><div class="fire-page"><div class="fire-section-heading"><span class="fire-section-title">日常消防注意事项</span></div><article class="fire-notice-card"><div class="fire-notice-title">{{ title }}</div><div v-html="html"></div></article></div></template>
