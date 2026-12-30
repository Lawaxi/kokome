<script setup>
import { computed } from 'vue'
import { publicMembers, person } from './base'
const props = defineProps({ video: Object })
const cast = computed(() => publicMembers.filter((k) => props.video.participants.includes(k)))
</script>

<template>
  <div class="attendance" aria-label="出席成员" v-if="cast.length">
    <span v-for="k in cast" :key="k" :class="k">{{ person(k) }}</span>
  </div>
</template>
