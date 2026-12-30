<script setup>
import { ref, computed, onBeforeMount, onMounted, onBeforeUnmount } from 'vue'
import { api } from './base.js'
import { ExternalLink } from 'lucide-vue-next'
const props = defineProps({ bv: String, cid: [Number, String], page: Number, start: Number })
const emit = defineEmits(['tick'])
const aim = ref(Math.max(0, Number(props.start) || 0))
const nonce = ref(0)
const ids = ref(null)
const ready = ref(false)
const blocked = ref(false)
const playerFrame = ref(null)
const monitor = window.__kokomePlayerCsp
let unsubscribe = () => {}
const controller = new AbortController()
onBeforeMount(() => {
  monitor?.reset()
  unsubscribe = monitor?.subscribe(() => { blocked.value = true }) || (() => {})
  if (monitor?.blocked) blocked.value = true
})
onMounted(async () => {
  const timer = setTimeout(() => controller.abort(), 4000)
  try {
    ids.value = await api('/embed/' + encodeURIComponent(props.bv), undefined, { signal: controller.signal })
  } catch (_) {
    // Fall back to the existing BV and CID.
  } finally {
    clearTimeout(timer)
    if (!disposed) ready.value = true
  }
})
let disposed = false
onBeforeUnmount(() => {
  disposed = true
  unsubscribe()
  controller.abort()
})
const iframe = computed(() => {
  const q = new URLSearchParams({ isOutside: 'true', bvid: props.bv, p: String(props.page || 1), autoplay: '0', t: String(Math.floor(aim.value)) })
  const cid = ids.value?.parts?.find(p => p.page === (props.page || 1))?.cid || props.cid
  if (ids.value?.aid) q.set('aid', String(ids.value.aid))
  if (cid) q.set('cid', String(cid))
  return 'https://player.bilibili.com/player.html?' + q.toString()
})
function seek(t) {
  aim.value = Math.max(0, Number(t) || 0)
  if (!blocked.value) nonce.value++
  emit('tick', aim.value)
}
defineExpose({ seek })
</script>
<template>
  <div>
    <div class="screen">
      <iframe v-if="ready && !blocked" ref="playerFrame" :key="nonce" :src="iframe" title="哔哩哔哩" scrolling="no" frameborder="0" allowfullscreen allow="autoplay; fullscreen; picture-in-picture" style="display:block;width:100%;height:100%;border:0"></iframe>
      <div v-if="blocked" class="desktop-mode-notice">请打开请求桌面版网页</div>
    </div>
    <div class="modes flex">
      <a :href="'https://www.bilibili.com/video/' + bv + '?p=' + page + '&t=' + Math.floor(aim)" target="_blank" rel="noopener">B 站<ExternalLink /></a>
    </div>
  </div>
</template>

<style scoped>
.desktop-mode-notice {
  width: 100%;
  height: 100%;
  display: grid;
  place-items: center;
  text-align: center;
  color: #fff;
  background: #25232a;
  font-size: 14px;
}
</style>
