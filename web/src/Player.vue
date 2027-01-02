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
const guide = ref(null)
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
      <div v-if="blocked" class="desktop-mode-notice"><span>请打开请求桌面版网页</span><button type="button" aria-haspopup="dialog" @click="guide.showModal()">教程</button></div>
    </div>
    <div class="modes flex">
      <a :href="'https://www.bilibili.com/video/' + bv + '?p=' + page + '&t=' + Math.floor(aim)" target="_blank" rel="noopener">B 站<ExternalLink /></a>
    </div>
  </div>
  <Teleport to="body">
    <dialog ref="guide" class="ua-guide" aria-label="请求桌面网站教程" @click="guide.close()">
      <button type="button" aria-label="关闭教程" autofocus>×</button>
      <div class="safari-tip">
        <svg class="guide-arrow" viewBox="0 0 120 112" aria-hidden="true">
          <path d="M114 105Q38 95 8 7M6 41L8 7l30 17"/>
        </svg>
        <p>Safari 浏览器点此
          <svg class="page-icon" viewBox="0 0 24 24" role="img" aria-label="页面菜单">
            <rect x="3" y="2" width="18" height="10" rx="2"/><path d="M3 17h18M3 22h18"/>
          </svg>
          <span>›</span> ··· <span>›</span> 请求桌面网站
        </p>
      </div>
      <div class="ua-tip">
        <p>可能在此，切换电脑 UA</p>
        <svg class="guide-arrow" viewBox="0 0 120 112" aria-hidden="true">
          <path d="M9 6Q71 25 60 105M39 78L60 105l24-24"/>
        </svg>
      </div>
    </dialog>
  </Teleport>
</template>
<style scoped>
.desktop-mode-notice{width:100%;height:100%;display:grid;place-items:center;align-content:center;gap:4px;text-align:center;color:white;background:#25232a;font-size:14px}
.desktop-mode-notice button{border:none;background:none;padding:6px 18px;color:#84caff;text-decoration:underline;text-underline-offset:4px}
dialog.ua-guide{position:fixed;inset:0;margin:0;padding:0;border:none;border-radius:0;box-shadow:none;width:100%;height:100%;height:100dvh;max-width:none;max-height:none;background:transparent;color:white;font:500 clamp(14px,4vw,18px)/1.75 system-ui,sans-serif;touch-action:none;overscroll-behavior:none}
dialog.ua-guide::backdrop{background:rgba(10,7,15,.81);backdrop-filter:none}
dialog.ua-guide button{outline:none!important;box-shadow:none!important;position:absolute;z-index:1;top:calc(10px + env(safe-area-inset-top));right:calc(12px + env(safe-area-inset-right));color:white;border:none;background:none;width:44px;height:44px;font:30px/1 system-ui;padding:0}
.ua-guide svg{display:block;fill:none;stroke:currentColor;stroke-width:3;stroke-linecap:round;stroke-linejoin:round}
.ua-guide .guide-arrow{width:clamp(52px,15dvh,130px);height:auto}
.ua-guide p{display:flex;justify-content:center;align-items:center;gap:.42em;margin:0;flex-wrap:wrap}
.safari-tip{position:absolute;top:calc(6px + env(safe-area-inset-top));left:calc(10px + env(safe-area-inset-left));right:calc(10px + env(safe-area-inset-right))}
.ua-guide .page-icon{width:1.28em;height:1.28em;stroke-width:1.8}
.safari-tip span{opacity:.72;font-size:1.3em}
.ua-tip{position:absolute;bottom:calc(6px + env(safe-area-inset-bottom));left:0;width:100%;display:grid;justify-items:center;gap:8px}
@media(min-width:600px){.safari-tip p{justify-content:start;margin-left:clamp(48px,13dvh,114px)}}
</style>
