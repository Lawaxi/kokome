<script setup>
import { setPageTitle } from './pageTitle'
import Attendance from './Attendance.vue'
import { ref, computed, watch, onMounted, nextTick, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  RefreshCw,
  Download,
  Upload,
  PenLine,
  Scissors,
  LoaderCircle,
  Check,
  LocateFixed,
  Info,
  ChevronDown,
} from 'lucide-vue-next'
import {
  api,
  state,
  owner,
  editor,
  people,
  person,
  toggle,
  fail,
  download,
  saveVideos,
  format,
  badges,
  title,
  total,
} from './base'
import Meta from './Meta.vue'
import Player from './Player.vue'
const route = useRoute(),
  router = useRouter(),
  bv = route.params.bv
const video = ref(),
  pg = ref(+route.query.p || 1),
  track = ref(+route.query.track || 0),
  current = ref(+route.query.t || 0),
  start = ref(current.value)
const targetSeq = ref(route.query.seq == null ? null : Number(route.query.seq))
const lines = ref([]),
  chat = ref([]),
  player = ref(),
  panel = ref(),
  loading = ref(true),
  editing = ref(false),
  changes = ref({}),
  dialog = ref(''),
  saving = ref(false)
const follow = ref(true),
  busy = ref(false),
  type = ref('subs'),
  xmlMode = ref('relative'),
  shift = ref(0),
  file = ref(),
  revision = ref(0)
const from = ref(format(start.value, true)),
  to = ref(format(start.value + 30, true)),
  pick = ref(null)
watch([video, pg], ([v, page]) => {
  if (!v || route.params.bv !== bv) return
  const name = v.title?.trim() || '直播回放'
  setPageTitle([v.date || (!v.title && bv), name, v.parts?.length > 1 && 'P' + page].filter(Boolean).join(' · '))
}, { deep: false })
const tracks = computed(() => video.value?.tracks || [])
const selected = computed(() => tracks.value.find((t) => t.id === track.value))
const rows = computed(() => (track.value ? lines.value : chat.value))
const part = computed(() => video.value?.parts[pg.value - 1])
const fmt = (t) => format(t, (total(video.value) || part.value?.duration_sec || 0) >= 3600)
const display = (t) =>
  [t.engine.startsWith('jxmn/') ? 'JXMN ' + t.engine.split('/').at(-1) : t.engine, t.version, '#' + t.id]
    .filter(Boolean)
    .join(' · ')
const addr = () => '/videos/' + bv + '/' + pg.value + '/'
const canEdit = computed(() => !!editor.value && track.value > 0)
const editChanged = computed(() => Object.keys(changes.value).length)
const active = computed(() => {
  if (targetSeq.value != null && track.value) {
    const exact = rows.value.findIndex(r => Number(r.seq) === targetSeq.value)
    if (exact >= 0) return exact
  }
  let a = rows.value,
    l = 0,
    h = a.length
  while (l < h) {
    let m = (l + h) >> 1
    if (a[m].start_sec <= current.value) l = m + 1
    else h = m
  }
  return l - 1
})
function center(behavior = 'auto') {
  let el = panel.value?.querySelector('.current')
  if (el && panel.value)
    panel.value.scrollTo({ top: el.offsetTop - panel.value.clientHeight * 0.37, behavior })
}
watch(active, () => {
  if (follow.value) nextTick(center)
})
function seek(t, seq = null) {
  targetSeq.value = seq
  current.value = t
  start.value = t
  follow.value = true
  player.value?.seek(t)
  nextTick(center)
}
let gen = 0
async function load() {
  const ticket = ++gen
  editing.value = false
  changes.value = {}
  loading.value = true
  const url = addr()
  try {
    const [a, b] = await Promise.all([api(url + 0), track.value ? api(url + track.value) : null])
    if (ticket !== gen) return
    chat.value = a.items
    revision.value = a.revision
    lines.value = b?.items || []
    follow.value = true
    loading.value = false
    await nextTick()
    center()
    const selectedTab = document.querySelector('.tracktabs .active')
    if (selectedTab)
      selectedTab.parentElement.scrollLeft = Math.max(
        0,
        selectedTab.offsetLeft - selectedTab.parentElement.clientWidth / 2,
      )
  } finally {
    if (ticket === gen) loading.value = false
  }
}
async function init() {
  dialog.value = ''
  video.value = await api('/videos/' + bv)
  if (!part.value) pg.value = 1
  if (!tracks.value.some((t) => t.id === track.value && t.status === 'complete'))
    track.value = tracks.value.find((t) => t.status === 'complete')?.id || 0
  if (!total(video.value))
    api('/videos/' + bv + '/durations')
      .then((d) => {
        video.value.parts = d.parts
      })
      .catch(() => {})
  await load()
}
const refreshing=ref(false)
async function reloadRemote(){
  if(editing.value||refreshing.value)return
  refreshing.value=true
  try{
    await api('/recording/refresh/'+bv,{revision:video.value.revision})
    await init()
  }finally{refreshing.value=false}
}
onMounted(init)
function page(n) {
  if (n === pg.value) return
  targetSeq.value = null
  pg.value = n
  router.replace({ query: { ...route.query, p: String(n), seq: undefined, t: undefined } })
  start.value = current.value = 0
  from.value = '00:00:00'
  to.value = '00:00:30'
  load()
}
function select(t) {
  targetSeq.value = null
  track.value = t
  load()
}
function change(row, field, value) {
  if (!canEdit.value) return
  const d = changes.value[row.id] || {
    id: row.id,
    content: row.content,
    revision: row.revision,
    speakers: row.speakers,
  }
  d[field] = value
  if (d.content === row.content && JSON.stringify(d.speakers) === JSON.stringify(row.speakers))
    delete changes.value[row.id]
  else changes.value[row.id] = d
}
async function save() {
  if (!canEdit.value) return
  if (!Object.keys(changes.value).length) {
    unedit()
    return
  }
  const anchor = scrollAnchor()
  saving.value = true
  try {
    await api(addr() + track.value, { changes: Object.values(changes.value), revision: revision.value })
    await init()
    follow.value = false
    await restoreAnchor(anchor)
  } finally {
    saving.value = false
  }
}
async function upload() {
  const files = Array.from(file.value.files)
  saving.value = true
  try {
    if (type.value === 'subs') {
      for (const f of files) {
        const data = new FormData()
        data.append('files', f)
        try {
          await api('/tracks', data)
        } catch (e) {
          throw new Error(f.name + ' · ' + e.message)
        }
      }
    } else {
      const data = new FormData()
      data.append('file', files[0])
      data.set('mode', xmlMode.value)
      data.set('shift', shift.value)
      data.set('revision', revision.value)
      await api('/videos/' + bv + '/chat/' + pg.value, data)
    }
    track.value = 0
    await init()
    if (type.value === 'chat') select(0)
  } finally {
    saving.value = false
  }
}
function secs(x) {
  if (!/^(?:\d+:){0,2}\d+(?:\.\d+)?$/.test(x)) throw Error('时间格式错误')
  return x.split(':').reduce((n, v) => n * 60 + Number(v), 0)
}
async function clip() {
  const a = secs(from.value),
    b = secs(to.value)
  busy.value = true
  try {
    await download(
      '/clips/' + bv + '/' + pg.value,
      { start: a, end: b },
      bv + '_P' + pg.value + '_' + a + '-' + b + '.mp4',
    )
  } finally {
    busy.value = false
  }
}
function choose(row) {
  if (!canEdit.value) return
  pick.value = row
  dialog.value = 'people'
}
function scrollAnchor() {
  const box = panel.value
  if (!box) return null
  const top = box.getBoundingClientRect().top
  const row = Array.from(box.querySelectorAll('.line')).find(el => el.getBoundingClientRect().bottom > top)
  return { key: row?.dataset.rowKey, offset: row ? row.getBoundingClientRect().top - top : 0, scroll: box.scrollTop }
}
async function restoreAnchor(anchor) {
  await nextTick()
  const box = panel.value
  if (!box || !anchor) return
  const row = Array.from(box.querySelectorAll('.line')).find(el => el.dataset.rowKey === anchor.key)
  box.scrollTop = row ? box.scrollTop + row.getBoundingClientRect().top - box.getBoundingClientRect().top - anchor.offset : anchor.scroll
}
function beginEdit() {
  if (!canEdit.value) return
  const anchor = scrollAnchor()
  follow.value = false
  editing.value = true
  restoreAnchor(anchor)
}
function unedit() {
  const anchor = scrollAnchor()
  changes.value = {}
  editing.value = false
  restoreAnchor(anchor)
}
function changeSpeaker(k) {
  if (!canEdit.value) return
  const r = pick.value,
    result = toggle(changes.value[r.id]?.speakers || r.speakers, k)
  if (result.length) change(r, 'speakers', result)
}
async function goIssue(n) {
  dialog.value = ''
  if (n.page && n.page !== pg.value) {
    pg.value = n.page
    start.value = current.value = n.start_sec
    from.value = format(n.start_sec, true)
    to.value = format(n.start_sec + 30, true)
    await load()
  } else seek(n.start_sec)
}
</script>
<template>
  <div class="watch" v-if="video">
    <section class="view scroll">
      <header>
        <router-link to="/replays" class="icon" aria-label="返回录播库"><ArrowLeft /></router-link>
        <h2>{{ title(video) }}</h2>
        <button v-if="owner" aria-label="修改视频信息" class="icon" @click="dialog = 'meta'">
          <PenLine />
        </button>
        <button v-if="owner" title="重新获取 B 站信息" aria-label="重新获取 B 站信息" class="icon" :disabled="editing || refreshing" @click="reloadRemote"><RefreshCw :class="{spin:refreshing}"/></button>
        <button v-if="owner" class="icon" aria-label="下载视频信息" @click="saveVideos([bv])">
          <Download />
        </button>
        <button v-if="owner" class="icon" aria-label="上传" @click="dialog = 'upload'"><Upload /></button>
      </header>
      <Player
        :key="pg"
        ref="player"
        :bv="bv"
        :cid="part?.cid"
        :page="pg"
        :start="start"
        @tick="current = $event"
      />
      <div class="partbar" :class="{ single: video.parts.length === 1 }">
        <select
          v-if="video.parts.length > 1"
          aria-label="分 P"
          :value="pg"
          @change="page(+$event.target.value)"
          :disabled="editing"
        >
          <option v-for="p in video.parts" :key="p.page" :value="p.page">
            P{{ p.page }} · {{ p.part_title }}
          </option>
        </select>
        <div class="meta">
          <span class="date">{{ video.date }} {{ video.start_time }}</span
          ><span v-for="c in badges(video)" :key="c.code" :style="{ '--c': c.color }">{{ c.label }}</span>
        </div>
      </div>
      <Attendance :video="video" />
      <div class="details" v-if="video.special_topics?.length || video.mc_topic">
        {{ video.special_topics?.join(' · ') }} <span v-if="video.mc_topic">MC · {{ video.mc_topic }}</span>
      </div>
      <section class="glass cutter">
        <h3><Scissors />制作切片</h3>
        <div class="flex">
          <label
            >起点<input v-model.trim="from" /><button
              class="icon"
              aria-label="取最近定位起点"
              @click="from = format(current, true)"
            >
              <LocateFixed /></button
          ></label>
          <label
            >终点<input v-model.trim="to" /><button
              class="icon"
              aria-label="取最近定位终点"
              @click="to = format(current, true)"
            >
              <LocateFixed /></button
          ></label>
          <button class="primary" :disabled="busy" @click="clip">
            <LoaderCircle v-if="busy" class="spin" /><Download v-else />下载
          </button>
        </div>
      </section>
    </section>
    <section class="glass transcript">
      <div class="tracktabs">
        <button :class="{ active: !track }" :disabled="editing" @click="select(0)">直播弹幕</button
        ><button
          v-for="t in tracks"
          :key="t.id"
          :title="t.engine"
          :disabled="editing"
          :class="{ active: track === t.id }"
          @click="t.status === 'failed' ? ((pick = t), (dialog = 'issues')) : select(t.id)"
        >
          {{ display(t) }}{{ t.status === 'failed' ? ' · 失败' : '' }}
        </button>
      </div>
      <div class="linecontrols" v-if="canEdit || !follow || selected?.details">
        <button
          v-if="selected?.details"
          @click="pick = selected; dialog = 'issues'"
        >
          <Info />识别记录 {{ selected.details.issues?.length || 0 }}
        </button>
        <button
          v-if="canEdit || !follow"
          :style="editing || follow ? { visibility: 'hidden' } : null"
          @click="follow = true; center()"
        >
          <LocateFixed />定位
        </button>
        <div v-if="canEdit" class="flex">
          <button
            :class="{ active: editing }"
            @click="editing ? unedit() : beginEdit()"
            :disabled="saving"
          >
            <PenLine />{{ editing ? '取消' : '编辑' }}</button
          ><button v-if="editing" class="primary" :disabled="saving" @click="save">
            <Check />保存 {{ editChanged }}
          </button>
        </div>
      </div>
      <div
        class="scroll lyrics"
        ref="panel"
        @wheel="follow = false"
        @touchmove="follow = false"
        @pointerdown.self="follow = false"
      >
        <div class="empty" v-if="loading"><LoaderCircle class="spin" /></div>
        <template v-else
          ><div
            v-for="(r, i) in rows"
            :key="track + '-' + r.id"
            :data-row-key="track + '-' + r.id"
            class="line"
            :class="{ current: active === i, dirty: changes[r.id] }"
          >
            <button class="time" @click="seek(r.start_sec, track ? r.seq : null)">{{ fmt(r.start_sec) }}</button>
            <div v-if="track" class="names" :class="{ selectable: editing }" @click="editing && choose(r)">
              <span
                class="speaker"
                v-for="k in changes[r.id]?.speakers || r.speakers"
                :key="k"
                :class="k"
                >{{ person(k) }}</span
              >
            </div>
            <span v-else class="author">{{ r.username }}</span>
            <div v-if="canEdit && editing" class="words editable-words">
              <div class="edit-mirror" aria-hidden="true">{{ (changes[r.id]?.content ?? r.content) + '\u200b' }}</div>
              <textarea
                rows="1"
                aria-label="编辑文字"
                :disabled="saving"
                :value="changes[r.id]?.content ?? r.content"
                @input="change(r, 'content', $event.target.value)"
              />
            </div>
            <div class="words" v-else>
              {{ r.content }}
            </div>
          </div></template
        >
        <SiteCredit />
      </div>
    </section>
    <Meta v-if="dialog === 'meta'" :video="video" @close="dialog = ''" @saved="init" />
    <Modal v-if="dialog === 'upload'" title="上传" @close="dialog = ''"
      ><form @submit.prevent="upload">
        <div class="flex">
          <button
            type="button"
            v-for="t in ['subs', 'chat']"
            :class="{ active: type === t }"
            @click="type = t"
          >
            {{ t === 'subs' ? '字幕 JSON' : '直播弹幕 XML' }}
          </button>
        </div>
        <input
          type="file"
          :key="type"
          ref="file"
          required
          :multiple="type === 'subs'"
          :accept="type === 'subs' ? '.json' : '.xml'"
        />
        <template v-if="type === 'chat'"
          ><label
            >P{{ pg }} · 时间轴<select v-model="xmlMode">
              <option value="relative">原始秒数</option>
              <option value="sent">首条消息归零</option>
            </select></label
          ><label>偏移（秒）<input type="number" step="any" v-model="shift" required /></label
        ></template>
        <button class="primary" :disabled="saving">
          <LoaderCircle v-if="saving" class="spin" />{{
            type === 'chat' ? '覆盖当前分 P 弹幕' : '批量上传'
          }}
        </button>
      </form></Modal
    >
    <Modal v-if="dialog === 'issues'" title="识别记录" @close="dialog = ''"
      ><h3>{{ display(pick) }}</h3>
      <p>{{ pick.uploaded }}</p>
      <div class="issue" v-for="n in pick.details.issues">
        <button class="time" v-if="n.start_sec != null" @click="goIssue(n)">{{ fmt(n.start_sec) }}</button
        >{{ n.message }}
      </div>
      <details>
        <summary>参数</summary>
        <pre>{{ JSON.stringify(pick.details, null, 2) }}</pre>
      </details></Modal
    >
    <Modal v-if="dialog === 'people'" title="说话人" @close="dialog = ''"
      ><div class="flex wrap">
        <button
          v-for="k in [...people, 'other']"
          :class="['speaker', k, { chosen: (changes[pick.id]?.speakers || pick.speakers).includes(k) }]"
          @click="changeSpeaker(k)"
        >
          {{ person(k) }}
        </button>
      </div></Modal
    >
  </div>
</template>

<style scoped>
.editable-words {
  display: grid;
  position: relative;
  min-width: 0;
  box-shadow: inset 0 -1px var(--line);
}
.edit-mirror, .line .editable-words textarea {
  grid-area: 1 / 1;
  font: inherit;
  letter-spacing: inherit;
  line-height: inherit;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: normal;
  padding: 0;
  margin: 0;
  min-width: 0;
}
.edit-mirror { visibility: hidden; }
.line .editable-words textarea {
  width: 100%;
  height: 100%;
  min-height: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  outline: none;
  resize: none;
  overflow: hidden;
  color: inherit;
  box-sizing: border-box;
}
.line .editable-words textarea:focus { outline: none; box-shadow: none; }
.editable-words:focus-within { box-shadow: inset 0 -1px var(--accent); }
button.time, button.time:hover, button.time:active, button.time:focus, button.time:focus-visible {
  background: transparent !important;
  box-shadow: none;
  -webkit-tap-highlight-color: transparent;
}
</style>
