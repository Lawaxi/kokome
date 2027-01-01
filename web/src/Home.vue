<script setup>
import Attendance from './Attendance.vue'
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Search,
  X,
  Upload,
  Download,
  Plus,
  Shuffle,
  Trash2,
  ChevronRight,
  Clock3,
  Play,
  LoaderCircle,
  MessagesSquare,
  Quote,
} from 'lucide-vue-next'
import {
  state,
  api,
  owner,
  people,
  publicMembers,
  person,
  title,
  format,
  total,
  toggle,
  refresh,
  badges,
  saveVideos,
  fail,
} from './base'
import Meta from './Meta.vue'
const route = useRoute(),
  router = useRouter()
const q = ref(String(route.query.q || '')),
  who = ref(
    String(route.query.who || '')
      .split(',')
      .filter((k) => people.includes(k)),
  ),
  cat = ref(route.query.cat || '')
const results = ref([]),
  more = ref(false),
  busy = ref(false),
  adding = ref(false),
  picked = ref([]),
  list = ref(),
  right = ref(),
  uploading = ref(false)
const searching = computed(() => !!q.value.trim() || who.value.length > 0)
const tabs = computed(() => {
  const tabs = [{ code: '', label: '全部' }, ...state.categories]
  tabs.splice(3, 0, { code: 'other', label: '其他' })
  return tabs
})
const filtered = computed(() =>
  state.videos.filter((v) =>
    cat.value === 'other' ? !v.categories.length : !cat.value || v.categories.includes(cat.value),
  ),
)
const map = computed(() => Object.fromEntries(state.videos.map((v) => [v.bvid, v])))
const time = (hit, t) => format(t, total(map.value[hit.bvid]) >= 3600)
function pieces(str) {
  const key = q.value.trim()
  if (!key) return [str]
  return str.split(new RegExp('(' + key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'ig'))
}
let timer,
  abort,
  loadingDurations = false
const waiting = new Set()
async function search(append = false) {
  abort?.abort()
  const c = (abort = new AbortController())
  const params = new URLSearchParams({ q: q.value.trim(), offset: append ? results.value.length : 0 })
  for (const k of who.value) params.append('who', k)
  busy.value = true
  try {
    const d = await api('/search?' + params, undefined, { signal: c.signal })
    if (!c.signal.aborted) {
      results.value = append ? [...results.value, ...d.items] : d.items
      more.value = d.more
      if (!append && right.value) right.value.scrollTop = 0
    }
  } catch (e) {
    fail(e)
  } finally {
    if (!c.signal.aborted) busy.value = false
  }
}
watch([q, who, cat], ([a, b, c], [old, peopleOld, category]) => {
  router.replace({ query: { q: a || undefined, who: b.join(',') || undefined, cat: c || undefined } })
  if (c !== category) {
    list.value.scrollTop = 0
    return
  }
  abort?.abort()
  clearTimeout(timer)
  busy.value = true
  timer = setTimeout(search, 200)
})
let obs
async function observe() {
  await nextTick()
  if (!window.IntersectionObserver) return
  obs?.disconnect()
  obs = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const b = entry.target.dataset.bv
        if (entry.isIntersecting && map.value[b] && !total(map.value[b])) waiting.add(b)
        else waiting.delete(b)
      }
      fetchDurations()
    },
    { root: list.value },
  )
  list.value.querySelectorAll('[data-bv]').forEach((el) => obs.observe(el))
}
async function fetchDurations() {
  if (loadingDurations) return
  loadingDurations = true
  try {
    while (waiting.size) {
      const b = waiting.values().next().value
      waiting.delete(b)
      if (!map.value[b] || total(map.value[b])) continue
      try {
        map.value[b].parts = (await api('/videos/' + b + '/durations')).parts
      } catch {}
    }
  } finally {
    loadingDurations = false
  }
}
async function reload() {
  adding.value = false
  await refresh()
  await observe()
}
watch(cat, observe)
onMounted(async () => {
  await Promise.all([reload(), search()])
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  abort?.abort()
  obs?.disconnect()
  waiting.clear()
})
async function importVideos(e) {
  let form = new FormData()
  for (const f of e.target.files) form.append('files', f)
  uploading.value = true
  try {
    await api('/videos/import', form)
    await reload()
  } finally {
    uploading.value = false
    e.target.value = ''
  }
}
const deleting = ref(false)
async function removeVideo(v) {
  if (deleting.value || !window.confirm(`删除站内录播「${title(v)}」？\n${v.date || ''}  ${v.bvid}\n关联字幕和直播弹幕将一并删除，无法撤销。`)) return
  deleting.value = true
  try {
    await api('/videos/' + v.bvid + '/delete', { revision: v.revision })
    picked.value = picked.value.filter(id => id !== v.bvid)
    waiting.delete(v.bvid)
    state.videos = state.videos.filter(item => item.bvid !== v.bvid)
    results.value = results.value.filter(item => item.bvid !== v.bvid)
    await Promise.all([observe(), search()])
  } finally {
    deleting.value = false
  }
}
</script>
<template>
  <div class="home" :class="{ searching }">
    <div class="filters">
                <h1 class="mast"><em>Replay</em>录播库</h1>
        <div class="search">
          <Search /><input type="text" aria-label="搜索台词" maxlength="120" v-model="q" /><button
            class="icon"
            v-if="q || who.length"
            aria-label="清空"
            @click="q = ''; who = []"
          >
            <X />
          </button>
        </div>
        <div class="persons">
          <button
            class="speaker"
            v-for="k in people"
            :key="k"
            :class="[k, { chosen: who.includes(k) }]"
            :style="publicMembers.includes(k) ? null : { display: 'none' }"
            :aria-pressed="who.includes(k)"
            @click="who = toggle(who, k)"
          >
            <i />{{ person(k) }}
          </button>
        </div>
      </div>
    <section class="glass sidebar">
      <div class="catalog">
        <h2 class="catalog-title">直播回放</h2>
        <div v-if="owner" class="tools">
          <button @click="adding = true"><Plus />添加</button
          ><label class="btn"
            ><Upload />导入<input
              hidden
              type="file"
              accept=".json"
              multiple
              @change="importVideos" /></label
          ><button :disabled="!state.videos.length" @click="saveVideos(picked)">
            <Download />{{ picked.length ? '下载 ' + picked.length : '下载全部' }}</button
          ><LoaderCircle v-if="uploading" class="spin" />
        </div>
        <div class="cats">
          <button
            v-for="c in tabs"
            :aria-pressed="cat === c.code"
            :key="c.code"
            :class="{ selected: c.code === cat }"
            @click="cat = c.code"
          >
            {{ c.label }}
          </button>
        </div>
        <div class="scroll videos" ref="list">
          <div v-for="v in filtered" :key="v.bvid" class="vrow" :data-bv="v.bvid">
            <input type="checkbox" v-if="owner" :value="v.bvid" v-model="picked" :aria-label="v.bvid" />
            <router-link :to="'/watch/' + v.bvid"
              ><div class="vtop">
                <span class="video-heading"><b>{{ title(v) }}</b><span v-if="v.has_subtitles" class="sub-label">字幕</span></span>
                <p><Clock3 />{{ total(v) ? format(total(v)) : '—' }}</p>
              </div>
              <div class="meta">
                <span class="date">{{ v.date || '—' }} {{ v.start_time?.slice(0, 5) }}</span
                ><span v-for="c in badges(v)" :key="c.code" :style="{ '--c': c.color }">{{ c.label }}</span
                ><span v-if="v.parts.length > 1">{{ v.parts.length }} P</span><ChevronRight /></div>
              <Attendance :video="v" />
            </router-link>
            <button v-if="owner" type="button" class="icon remove-video" :disabled="deleting"
              :aria-label="'删除录播 ' + v.bvid" @click="removeVideo(v)"><Trash2 /></button>
          </div>
          <SiteCredit />
        </div>
      </div>
    </section>
    <section class="hits scroll" ref="right">
      <header>
        <h2>
          <MessagesSquare v-if="searching" /><Quote v-else />{{ searching ? '搜索结果' : '随机台词' }}
        </h2>
        <LoaderCircle v-if="busy" class="spin" /><button v-else-if="!searching" @click="search()">
          <Shuffle />换一批
        </button>
      </header>
      <router-link
        v-for="r in results"
        :key="[r.track, r.page, r.seq].join('-')"
        :to="{ path: '/watch/' + r.bvid, query: { p: r.page, t: r.start_sec, track: r.track, seq: r.seq } }"
        class="glass result"
      >
        <div class="rhead">
          <span>{{ map[r.bvid]?.date }}</span
          ><i />
          <div class="hitname">{{ title(map[r.bvid]) }}</div>
          <span v-if="map[r.bvid]?.parts.length > 1">P{{ r.page }}</span
          ><small v-if="r.multiple" class="setno">#{{ r.track }}</small
          ><b><Play fill="currentColor" />{{ time(r, r.start_sec) }}</b>
        </div>
        <div
          v-for="l in r.context"
          :key="l.seq"
          class="utter"
          :class="{
            focus: l.seq === r.seq,
            far: Math.abs(l.seq - r.seq) > 1,
            'fade-top': !searching && l.seq === r.seq - 3,
            'fade-bottom': !searching && l.seq === r.seq + 3,
          }"
        >
          <div class="names">
            <span v-for="k in l.speakers" :key="k" class="speaker" :class="k">{{ person(k) }}</span>
          </div>
          <div>
            <template v-for="(seg, i) in pieces(l.content)" :key="i"
              ><mark v-if="i % 2">{{ seg }}</mark
              ><template v-else>{{ seg }}</template></template
            >
          </div>
        </div>
      </router-link>
      <button class="more" v-if="more && !busy" @click="search(true)">加载更多</button>
      <SiteCredit />
    </section>
    <Meta v-if="adding" @close="adding = false" @saved="reload" />
  </div>
</template>
