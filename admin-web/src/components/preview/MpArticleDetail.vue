<script setup lang="ts">defineProps<{ title: string; html: string; date: string }>()</script>
<template><div class="fire-page"><article class="fire-article fire-panel"><div class="fire-article-title">{{ title }}</div><div class="fire-article-meta">{{ date || '发布后显示日期' }}</div><div class="fire-article-body" v-html="html"></div></article><div class="fire-back">返回消防专区</div></div></template>
