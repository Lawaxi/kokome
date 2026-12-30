<script setup>
import { onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
defineProps({ title: String })
const emit = defineEmits(['close'])
const d = ref()
onMounted(() => d.value.showModal())
</script>
<template>
  <dialog ref="d" @cancel.prevent="emit('close')" @click.self="emit('close')">
    <div class="modal">
      <header>
        <strong>{{ title }}</strong
        ><button type="button" class="icon" aria-label="关闭" @click="emit('close')"><X /></button>
      </header>
      <slot />
    </div>
  </dialog>
</template>
