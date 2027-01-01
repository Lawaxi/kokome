<script setup>
import { siNeteasecloudmusic } from 'simple-icons'
import { computed, ref, onUnmounted } from 'vue'
import { Play, Pause } from 'lucide-vue-next'
import { songs } from './data'
const audio = new Audio(), now = ref(''), on = ref(false), t = ref(0), d = ref(0), bad = ref('')
const lyrics = ref([])
let pending, frame
function parseLrc(source) {
  const offset = Number(source.match(/\[offset:\s*([+-]?\d+)\]/i)?.[1] || 0)
  const rows = new Map(), plain = []
  for (const line of source.split(/\r?\n/)) {
    const tags = [...line.matchAll(/\[(\d+):(\d{1,2})(?:[.:](\d+))?\]/g)]
    if (!tags.length) continue
    const last = tags.at(-1)
    const text = line.slice(last.index + last[0].length).replace(/<\d+:\d+(?:\.\d+)?>/g, '').trim()
    if (text) plain.push(text)
    for (const [, min, sec, fraction] of tags) {
      const ms = (+min * 60 + +sec) * 1000 + Number((fraction || '').padEnd(3,'0').slice(0,3)) - offset
      if (!rows.get(ms)) rows.set(ms, text)
    }
  }
  if (rows.size === 1 && rows.has(-offset) && plain.length > 1) return plain.map((text, i) => [i, text, true])
  return [...rows].sort((a,b) => a[0] - b[0])
}
async function loadLyrics(title) {
  pending?.abort()
  lyrics.value = []
  const controller = pending = new AbortController()
  for (const name of [title + ' - 见习魔女KOKOME', title]) {
    try {
      const response = await fetch('/music/' + encodeURIComponent(name) + '.lrc', { signal: controller.signal })
      if (!response.ok) continue
      const lines = parseLrc(await response.text())
      if (controller.signal.aborted) return
      if (lines.length) { lyrics.value = lines; return }
    } catch {
      if (controller.signal.aborted) return
    }
  }
}
const current = computed(() => {
  const lines = lyrics.value
  if (lines[0]?.[2]) return d.value > 0 ? lines[Math.min(lines.length - 1, Math.floor(t.value / d.value * lines.length))] : undefined
  let lo = 0, hi = lines.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (lines[mid][0] <= t.value * 1000) lo = mid + 1
    else hi = mid
  }
  return lines[lo - 1]
})
function sync() {
  cancelAnimationFrame(frame)
  t.value = audio.currentTime
  if (!audio.paused && !audio.ended) frame = requestAnimationFrame(sync)
}
audio.onplay = () => { on.value = true; sync() }
audio.onpause = () => { on.value = false; sync() }
audio.onended = () => { on.value = false; cancelAnimationFrame(frame); t.value = 0 }
audio.onseeking = audio.onseeked = sync
audio.onloadedmetadata = audio.ondurationchange = () => {
  d.value = Number.isFinite(audio.duration) ? audio.duration : 0
}
const progress = computed(() => d.value > 0 ? Math.min(1, Math.max(0, t.value / d.value)) : 0)
function seek(event) {
  if (!d.value) return
  audio.currentTime = t.value = event.target.valueAsNumber
}
audio.onerror = () => { bad.value = now.value; on.value = false }
function toggle(s) {
  if (now.value === s.id && !audio.paused) return audio.pause()
  if (now.value !== s.id || bad.value === s.id) {
    now.value = s.id; bad.value = ''; t.value = d.value = 0
    loadLyrics(s.title)
    audio.src = encodeURI('/music/' + s.title + ' - 见习魔女KOKOME.mp3')
  }
  audio.play().catch(() => {})
}
const clock = (x) => Math.floor(x / 60) + ':' + String(Math.floor(x % 60)).padStart(2, '0')
onUnmounted(() => { pending?.abort(); audio.pause(); cancelAnimationFrame(frame) })
</script>
<template>
  <div class="page scroll songs">
    <h1>原创曲<em>Discography</em></h1>
    <ol class="timeline">
      <li v-for="s in songs" :key="s.id" :class="{ playing: on && now === s.id }">
        <svg class="thread" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="M50 0C74 30 74 70 50 100" /></svg>
        <button class="disc" @click="toggle(s)" :aria-label="(on && now === s.id ? '暂停 ' : '播放 ') + s.title">
          <svg class="orbit" viewBox="0 0 300 300" aria-hidden="true"><g fill="none" stroke="#ae5079" transform="rotate(-17 150 150)"><ellipse cx="150" cy="150" rx="150" ry="122" opacity=".55"/><ellipse cx="150" cy="150" rx="157" ry="128" stroke-width="2" stroke-linecap="round" stroke-dasharray=".1 8" opacity=".52"/></g><path fill="#c16a8a" d="M19 57q1 16 13 17-12 1-13 17-1-16-13-17 12-1 13-17M271 208l4 10 8 2-8 2-4 10-3-10-8-2 8-2Z"/></svg>
          <span class="vinyl"><img :src="s.cover" :style="{ objectPosition: s.pos }" alt="" /></span>
          <span class="knob"><Pause v-if="on && now === s.id" /><Play v-else /></span>
        </button>
        <i class="node" />
        <div class="info">
          <time>{{ s.date }}</time>
          <h2>{{ s.title }}</h2>
          <template v-if="now === s.id && bad !== s.id">
            <div class="song-progress">
              <p>{{ clock(t) }} / {{ clock(d) }}</p>
              <div class="seek" :style="{ '--played': progress * 100 + '%' }">
                <input type="range" min="0" :max="d || 1" :disabled="!d" step="any" :value="d ? t : 0" @input="seek" aria-label="进度" />
              </div>
              <div v-if="lyrics.length" class="song-line">
                <Transition name="verse">
                  <span v-if="current?.[1]" :key="current[0]" :title="current[1]">{{ current[1] }}</span>
                </Transition>
              </div>
            </div>
          </template>
          <a :href="s.url" target="_blank" rel="noopener" class="netease" aria-label="网易云音乐"><svg viewBox="-6 -6 36 36" aria-hidden="true"><circle cx="12" cy="12" r="18" fill="currentColor" /><path :d="siNeteasecloudmusic.path" fill="white" /></svg></a>
        </div>
      </li>
    </ol>
    <SiteCredit />
  </div>
</template>
<style scoped>
.info{min-width:0;grid-template-columns:minmax(0,1fr)}
.song-progress{width:min(100%,340px);min-width:0}
.seek{position:relative;height:28px;margin-inline:7px;direction:ltr}
.seek::before,.seek::after{content:'';position:absolute;top:50%;border-radius:99px;pointer-events:none}
.seek::before{inset-inline:0;height:4px;transform:translateY(-50%);background:linear-gradient(to right,var(--accent) var(--played),var(--tint) var(--played))}
.seek::after{left:var(--played);width:14px;height:14px;transform:translate(-50%,-50%);background:var(--accent)}
.song-progress .seek input{position:absolute;inset:0 -7px;width:calc(100% + 14px);height:100%;margin:0;padding:0;border:0;opacity:0;cursor:pointer;appearance:none}
.seek input::-webkit-slider-thumb{appearance:none;width:14px;height:14px}
.seek input::-moz-range-thumb{width:14px;height:14px;border:0}
.seek:has(input:focus-visible){outline:1px solid var(--accent);outline-offset:3px}
.song-line{position:relative;height:28px;overflow:hidden;font:16px/28px var(--hand);color:var(--accent)}
.song-line span{position:absolute;inset:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.verse-enter-active,.verse-leave-active{transition:opacity .32s ease,transform .32s ease}
.verse-enter-from{opacity:0;transform:translateY(90%)}
.verse-leave-to{opacity:0;transform:translateY(-90%)}
@media(max-width:760px),(max-aspect-ratio:1/1){
  .songs .timeline li:has(.song-line){min-height:246px}
  .song-line{font-size:14px}
}
@media(prefers-reduced-motion:reduce){
  .verse-enter-active,.verse-leave-active{transition:none}
}
</style>
