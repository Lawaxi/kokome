<script setup>
import { ref } from 'vue'
defineProps({ m: Object, src: String })
const missing = ref(false)
</script>
<template>
  <span class="portrait">
    <img v-if="!missing" :src="src || '/photos/' + m.id + '.png'" :alt="m.name" @error="missing = true" />
    <img v-else-if="!src" :src="'/photos/home/' + m.id + '.webp'" :alt="m.name" />
  </span>
</template>
