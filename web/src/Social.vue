<script setup>
import { ref } from 'vue'
import { siSinaweibo, siTiktok, siXiaohongshu, siBilibili, siQq } from 'simple-icons'
defineProps({ links: Array, named: Boolean })
const icons = { weibo: siSinaweibo, douyin: siTiktok, xiaohongshu: siXiaohongshu, bilibili: siBilibili, qq: siQq }
const titles = { weibo: '微博', douyin: '抖音', xiaohongshu: '小红书', bilibili: 'B站', qq: 'QQ群' }
const open = ref(false), copied = ref(false)
async function copy(n) {
  try { await navigator.clipboard.writeText(n); copied.value = true } catch {}
}
</script>
<template>
  <span class="social" :class="{ named }">
    <template v-for="l in links" :key="l.url || l.number">
      <a v-if="l.url" :href="l.url" target="_blank" rel="noopener" :title="titles[l.p]" :aria-label="titles[l.p] + ' ' + l.name" :style="{ '--brand': '#' + icons[l.p].hex }">
        <svg viewBox="-6 -6 36 36"><circle cx="12" cy="12" r="18" /><path :d="icons[l.p].path" /></svg>
        <span v-if="named">{{ l.name || titles[l.p] + '主页' }}</span>
      </a>
      <span v-else class="qq">
        <button :aria-label="titles[l.p]" :aria-expanded="open" :style="{ '--brand': '#' + icons[l.p].hex }" @click="open = !open; copied = false">
          <svg viewBox="-6 -6 36 36"><circle cx="12" cy="12" r="18" /><path :d="icons[l.p].path" /></svg>
        </button>
        <span v-if="open" class="pop">群号 <b>{{ l.number }}</b><button @click="copy(l.number)">{{ copied ? '已复制' : '复制' }}</button></span>
      </span>
    </template>
  </span>
</template>
<style scoped>
.social { display: inline-flex; align-items: center; gap: 8px; letter-spacing: 0 }
a { display: inline-flex; align-items: center; gap: 6px; color: var(--muted) }
.qq { position: relative; display: inline-flex }
.qq > button { display: inline-flex; padding: 0; border: 0; background: none }
svg { width: 20px; height: 20px; flex: none }
circle { fill: var(--muted); transition: fill .2s }
path { fill: white }
@media (hover:hover){a:hover circle, .qq > button:hover circle { fill: var(--brand) }}
a[data-pressed] circle, .qq > button[data-pressed] circle, .named circle { fill: var(--brand); transition-duration:60ms }
.named { flex-wrap: wrap; gap: 10px 18px }
.named a { font-size: 13px }
.pop { position: absolute; right: 0; top: 28px; z-index: 20; display: flex; align-items: center; gap: 8px; white-space: nowrap; padding: 8px 12px; border-radius: 14px; background: var(--soft); box-shadow: 0 10px 30px #7a2a5833; font-size: 13px }
.pop b { user-select: all }
.pop button { padding: 3px 10px; font-size: 12px }
</style>
