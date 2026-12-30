<script setup>
import { ref, watch, computed, onBeforeUnmount, nextTick } from 'vue'
import { api, format } from './base'
import { MessagesSquare, ExternalLink, RefreshCw } from 'lucide-vue-next'
const props = defineProps({ bv: String, page: Number, start: Number, chat: Array })
const emit = defineEmits(['tick', 'mode'])
const mode = ref('loading'),
  split = ref(false),
  video = ref(),
  audio = ref(),
  frame = ref(),
  wrap = ref()
const now = ref(props.start),
  aim = ref(props.start),
  nonce = ref(0),
  overlay = ref(true),
  playing = ref(false),
  flying = ref([])
const url = computed(() => '/api/stream/' + props.bv + '/' + props.page + '/')
const iframe = computed(
  () =>
    'https://player.bilibili.com/player.html?bvid=' +
    props.bv +
    '&p=' +
    props.page +
    '&t=' +
    Math.floor(aim.value) +
    '&autoplay=1&danmaku=0',
)
let setup = 0,
  last = aim.value - 0.01,
  stall,
  initial = true
function official() {
  ++setup
  clearTimeout(stall)
  aim.value = now.value
  mode.value = 'official'
  playing.value = false
}
async function sync() {
  const gen = ++setup
  mode.value = 'loading'
  clearTimeout(stall)
  stall = setTimeout(() => {
    if (gen === setup) official()
  }, 12000)
  try {
    const d = await api('/source/' + props.bv + '/' + props.page)
    if (gen !== setup) return
    clearTimeout(stall)
    split.value = d.split
    mode.value = 'native'
    stall = setTimeout(() => {
      if (video.value && video.value.readyState < 1) official()
    }, 15000)
  } catch {
    if (gen === setup) official()
  }
}
function fixAudio() {
  let a = audio.value,
    v = video.value
  if (!a || !v) return
  a.volume = v.volume
  a.muted = v.muted
  a.playbackRate = v.playbackRate
  if (a.readyState && Math.abs(a.currentTime - v.currentTime) > 0.22) a.currentTime = v.currentTime
  if (v.paused || v.seeking || v.readyState < 3) a.pause()
  else if (a.paused)
    a.play().catch((e) => {
      if (e.name === 'NotAllowedError') v.pause()
    })
}
function tick() {
  if (!video.value) return
  const t = video.value.currentTime
  if (initial && !playing.value) return
  if (initial) {
    initial = false
    last = t < 1 ? -0.01 : t - 0.25
  }
  now.value = t
  emit('tick', t)
  fixAudio()
  if (t < last || t - last > 1.5) flying.value = []
  if (overlay.value && props.chat && t >= last && t - last < 1.5 && playing.value) {
    const rows = props.chat
    let l = 0,
      r = rows.length
    while (l < r) {
      let m = (l + r) >> 1
      if (rows[m].start_sec <= last) l = m + 1
      else r = m
    }
    for (; l < rows.length && rows[l].start_sec <= t; l++) {
      let row = rows[l]
      const lane = (row.id - 1) % 7
      const ahead = flying.value.filter((x) => x.lane === lane && t - x.start_sec < 3).length
      if (ahead < 3) flying.value.push({ ...row, lane, delay: ahead * 2.9, top: 5 + lane * 9 })
    }
  }
  last = t
}
function seek(t) {
  aim.value = now.value = t
  emit('tick', t)
  last = t - 0.01
  initial = true
  flying.value = []
  if (video.value) {
    video.value.currentTime = t
    video.value.play().catch(() => {})
  }
  if (mode.value === 'official') nonce.value++
}
function ready() {
  clearTimeout(stall)
  if (!video.value) return
  video.value.currentTime = aim.value
  last = aim.value - 0.01
  video.value.play().catch(() => {})
}
function pause() {
  playing.value = false
  audio.value?.pause()
}
function play() {
  playing.value = true
  fixAudio()
}
function end(id) {
  flying.value = flying.value.filter((r) => r.id !== id)
}
watch(mode, (v) => emit('mode', v))
onBeforeUnmount(() => {
  ++setup
  clearTimeout(stall)
  pause()
})
defineExpose({ seek })
sync()
</script>
<template>
  <div>
    <div class="screen" ref="wrap">
      <template v-if="mode === 'native'">
        <video
          ref="video"
          :src="url + 0"
          controls
          playsinline
          preload="metadata"
          @loadedmetadata="ready"
          @timeupdate="tick"
          @playing="play"
          @pause="pause"
          @waiting="pause"
          @seeking="pause"
          @seeked="fixAudio"
          @volumechange="fixAudio"
          @ratechange="fixAudio"
          @error="official"
        />
        <audio
          v-if="split"
          ref="audio"
          :src="url + 1"
          preload="auto"
          @loadedmetadata="fixAudio"
          @canplay="fixAudio"
          @error="official"
        />
        <div class="floating" v-if="overlay">
          <b
            v-for="c in flying"
            :key="c.id"
            :style="{
              top: c.top + '%',
              animationDelay: c.delay + 's',
              animationPlayState: playing ? 'running' : 'paused',
            }"
            @animationend="end(c.id)"
            >{{ c.content }}</b
          >
        </div>
      </template>
      <iframe
        v-else-if="mode === 'official'"
        :key="nonce"
        :src="iframe"
        title="哔哩哔哩"
        allowfullscreen
        allow="autoplay; fullscreen; picture-in-picture"
      ></iframe>
      <RefreshCw v-else class="spin" />
    </div>
    <div class="modes flex">
      <button @click="mode === 'official' ? sync() : official()">
        <RefreshCw />{{ mode === 'official' ? '同步播放' : 'B 站播放器' }}
      </button>
      <button
        v-if="mode === 'native' && chat?.length"
        :class="{ active: overlay }"
        @click="overlay = !overlay; flying = []"
      >
        <MessagesSquare />弹幕
      </button>
      <a
        :href="'https://www.bilibili.com/video/' + bv + '?p=' + page + '&t=' + Math.floor(now)"
        target="_blank"
        rel="noopener"
        >B 站<ExternalLink
      /></a>
    </div>
  </div>
</template>
