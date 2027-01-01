<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { api, editor, owner, toggle, fail } from './base'
import {
  FolderOpen,
  Radio,
  SlidersHorizontal,
  RefreshCw,
  ArrowUp,
  ArrowDown,
  Trash2, X, ChevronDown,
  Download,
  Play,
} from 'lucide-vue-next'
import BiliPost from './BiliPost.vue'
import { Send } from 'lucide-vue-next'
import RecRemote from './RecRemote.vue'
const sections = [
  ['本地录播管理', FolderOpen],
  ['B 站投稿', Send],
  ['主播列表', Radio],
  ['设置', SlidersHorizontal],
]
const postKey = ref(0)
const collapsed = ref(false)
const tab = ref(0),
  list = ref([]),
  chosen = ref([]),
  jobs = ref([]),
  filter = ref(''),
  info = ref({}),
  draft = ref(null),
  preview = ref(),
  busy = ref(false),
  video = ref()
watch(() => chosen.value.length, n => { if (!n) collapsed.value = false })
watch(owner, (ok) => {
  if (!ok) {
    tab.value = 0
    close()
  }
})
const prefix = '/recording'
const url = (f) => '/api/recording/file?ref=' + encodeURIComponent(f.ref)
const shown = computed(() =>
  list.value.filter((f) => f.name.toLowerCase().includes(filter.value.toLowerCase())),
)
const localJobs = computed(() => jobs.value.filter((j) => j.op !== 'upload'))
const running = computed(() => jobs.value.some((j) => j.state === 'running'))
let timer
const screen = window.matchMedia('(max-width:900px), (hover:none) and (pointer:coarse)')
const desktop = ref(!screen.matches)
function resize() {
  desktop.value = !screen.matches
  if (desktop.value && editor.value) load()
  else close()
}
async function load() {
  if (!desktop.value || !editor.value) return
  info.value = await api(prefix + '/files')
  list.value = info.value.items
  chosen.value = chosen.value.map((o) => list.value.find((f) => f.ref === o.ref)).filter(Boolean)
  await progress(false)
}
async function progress(reload = true) {
  const was = running.value
  jobs.value = (await api(prefix + '/jobs')).items
  if (was && !running.value && reload) await load()
}
onMounted(() => {
  screen.addEventListener('change', resize)
  load().catch(fail)
  timer = setInterval(() => {
    if (desktop.value && editor.value && !document.hidden && tab.value <= 1) progress().catch(fail)
  }, 4000)
})
const source = ref('')
function close() {
  source.value = ''
  draft.value = null
}
onUnmounted(() => {
  clearInterval(timer)
  close()
  screen.removeEventListener('change', resize)
})
function move(i, delta) {
  const a = chosen.value
  a.splice(i + delta, 0, a.splice(i, 1)[0])
}
async function remove(f) {
  if (!confirm('删除文件「' + f.name + '」？')) return
  await api(prefix + '/remove', { ref: f.ref })
  await load()
}
function open(op, files) {
  const f = files[0]
  draft.value = {
    op,
    files: files.map((x) => x.ref),
    start: '',
    end: '',
    exact: false,
  }
  preview.value = f
  if (op === 'clip') {
    source.value = /\.mp4$/i.test(f.name) ? url(f) : ''
  }
}
async function run(d) {
  if (busy.value) return
  busy.value = true
  try {
    const job = await api(prefix + '/run', d.op === 'clip' && !owner.value ? { ...d, exact: false } : d)
    jobs.value = [job, ...jobs.value.filter((j) => j.id !== job.id)]
    close()
    if (d.op !== 'retry') chosen.value = []
    if (d.op === 'upload') postKey.value++
  } finally {
    busy.value = false
  }
}
const size = (b) =>
  b >= 1073741824 ? (b / 1073741824).toFixed(2) + ' GB' : (b / 1048576).toFixed(1) + ' MB'
</script>
<template>
  <div v-if="editor && desktop" class="studio">
    <aside>
      <h2>录播上传</h2>
      <template v-for="([label, icon], i) in sections" :key="label"
        ><button v-if="!i || owner" :class="{ current: tab === i }" @click="tab = i">
          <component :is="icon" />{{ label }}
        </button></template
      >
    </aside>
    <section v-if="!tab" class="desk scroll">
      <div class="bar">
        <h2>本地录播管理</h2>
        <span>{{ shown.length }} 个文件</span
        ><input aria-label="搜索文件" type="search" v-model="filter" /><button
          aria-label="刷新"
          @click="load"
        >
          <RefreshCw />
        </button>
      </div>
      <p v-if="info.mounted === false">未找到录制目录</p>
      <details v-if="localJobs.length" :open="running || localJobs[0].state !== 'done'">
        <summary>处理记录 · {{ localJobs[0].msg }} {{ localJobs[0].percent }}%</summary>
        <div v-for="j in localJobs" :key="j.id" class="bar job">
          <span>{{ j.name }}</span><b>{{ j.msg }}</b
          ><progress v-if="j.state === 'running'" :value="j.percent" max="100" /><router-link
            v-if="j.bvid"
            :to="'/watch/' + j.bvid"
            >{{ j.bvid }}</router-link
          ><button v-if="j.state === 'pending'" @click="run({ op: 'retry', id: j.id })">重试入库</button
          ><a v-if="j.result" :href="url({ ref: j.result }) + '&download=1'">下载</a>
        </div>
      </details>
      <section class="queue" :class="{ populated: chosen.length }" aria-label="已选录播">
        <div class="queue-tools">
          <button class="queue-count" :disabled="!chosen.length" :aria-expanded="!!chosen.length && !collapsed"
            aria-controls="chosen-files" @click="collapsed = !collapsed">
            已选 <b>{{ chosen.length }}</b><ChevronDown v-if="chosen.length" />
          </button>
          <button :disabled="!chosen.length" @click="chosen = []">清空</button>
          <button v-if="owner" :disabled="chosen.length < 2 || running" @click="open('merge', chosen)">合并</button>
          <button v-if="owner" class="primary" :disabled="!chosen.length" @click="tab = 1">去投稿</button>
        </div>
        <ol id="chosen-files" v-show="chosen.length && !collapsed">
          <li v-for="(f,i) in chosen" :key="f.ref">
            <b>P{{ i + 1 }}</b>
            <span :title="f.name">{{ f.name }}</span>
            <button :disabled="i===0" @click="move(i,-1)" aria-label="上移"><ArrowUp /></button>
            <button :disabled="i===chosen.length-1" @click="move(i,1)" aria-label="下移"><ArrowDown /></button>
            <button @click="chosen.splice(i,1)" aria-label="取消选择" title="取消选择"><X /></button>
          </li>
        </ol>
      </section>
      <article v-for="f in shown" :key="f.ref">
        <label
          ><input
            type="checkbox"
            :checked="chosen.includes(f)"
            @change="chosen = toggle(chosen, f)"
          /><span :title="f.name"
            >{{ f.name
            }}<small
              >{{ f.date }} {{ f.start_time }}　{{ size(f.size) }}　{{ f.xml ? 'XML' : '' }}</small
            ></span
          ></label
        >
        <button @click="open('clip', [f])"><Play />预览 / 切片</button>
        <a :href="url(f) + '&download=1'" aria-label="下载"><Download /></a>
        <button v-if="f.delete" :disabled="running" aria-label="删除" @click="remove(f)">
          <Trash2 />
        </button>
      </article>
    </section>
    <KeepAlive v-if="owner" :max="1"
      ><BiliPost
        v-if="tab === 1 && info.items"
        :key="postKey"
        v-model:chosen="chosen"
        :info="info"
        :jobs="jobs"
        :running="running"
        :busy="busy"
        @back="tab = 0"
        @run="run"
    /></KeepAlive>
    <RecRemote v-if="owner && tab > 1" :key="tab" :settings="tab === 3" />
    <Modal v-if="draft" :title="{ clip: '预览与切片', merge: '合并录播' }[draft.op]" @close="close">
      <form @submit.prevent="run(draft)" class="pub">
        <template v-if="draft.op === 'clip'">
          <video
            v-if="source"
            :key="source"
            ref="video"
            :src="source"
            controls
            playsinline
            preload="metadata"
          ></video>
          <div class="bar">
            <a :href="url(preview) + '&download=1'">下载原文件</a>
          </div>
          <div v-for="key in ['start', 'end']" :key="key" class="bar">
            <label>{{ key === 'start' ? '起点' : '终点' }}<input v-model="draft[key]" /></label
            ><button type="button" :disabled="!video" @click="draft[key] = video.currentTime.toFixed(3)">
              取当前时间
            </button>
          </div>
          <label v-if="owner" class="tick"><input type="checkbox" v-model="draft.exact" />重新编码</label>
        </template>
        <template v-else
          ><div v-for="(f, i) in draft.files" :key="f">
            {{ i + 1 }}　{{ f.slice(f.lastIndexOf('/') + 1) }}
          </div>
          <label class="tick"><input type="checkbox" v-model="draft.exact" />统一编码</label></template
        >
        <button class="primary" :disabled="busy || running">
          {{ { merge: '开始合并', clip: '制作切片' }[draft.op] }}
        </button>
      </form></Modal
    >
  </div>
</template>
<style>
.studio {
  height: 100%;
  display: grid;
  grid-template-columns: 176px minmax(0, 1fr);
  gap: 32px;
  max-width: 1240px;
  margin: auto;
  font-size: 14px;
  text-align: left;
}
.studio aside {
  display: flex;
  flex-direction: column;
  gap: 10px;
  border-right: 1px solid var(--line);
  padding: 12px 20px 20px 0;
}
.studio aside button {
  justify-content: flex-start;
  gap: 9px;
  padding: 11px 14px;
  background: transparent;
}
.studio aside .current,
.studio article:hover,
.studio .remote-group {
  background: #ffffff63;
  border-radius: 14px;
}
.studio h2 {
  font-size: 21px;
  margin: 0 0 10px;
}
.studio .desk {
  min-width: 0;
  overflow: auto;
  padding: 12px 15px 40px 0;
}
.studio .bar,
.studio article,
.studio article label,
.studio .tick {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-direction: row;
}
.studio .bar {
  flex-wrap: wrap;
  margin: 5px 0 10px;
}
.studio .bar > span,
.studio article label,
.studio .bar > label,
.studio .bar h2 {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.studio article {
  padding: 13px 12px;
  border-bottom: 1px solid var(--line);
}
.studio article label,
.studio summary {
  cursor: pointer;
}
.studio article small {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-top: 5px;
}
.studio .queue {
  position:sticky; top:0; z-index:2; margin:12px 0;
  border:1px solid var(--line); border-radius:15px;
  background:#251e37; box-shadow:0 7px 18px #100b201c;
}
.studio .queue.populated { border-color:#c9acff55 }
.queue-tools { display:flex; align-items:center; gap:8px; padding:9px 12px }
.queue-tools .queue-count { margin-right:auto; border:none; background:none; padding:6px; gap:9px }
.queue-count b { color:var(--accent); font-size:16px; font-variant-numeric:tabular-nums }
.queue-count[aria-expanded=true] svg { transform:rotate(180deg) }
.studio .queue ol {
  margin:0; padding:3px 12px; list-style:none; border-top:1px solid var(--line);
  max-height:clamp(70px,22dvh,202px); overflow-y:auto; scrollbar-width:thin;
}
.studio .queue li {
  display:grid; grid-template-columns:44px minmax(0,1fr) repeat(3,32px);
  gap:5px; align-items:center; padding:5px 0; font-size:13px;
}
.studio .queue li + li { border-top:1px solid #ffffff10 }
.queue li b { color:var(--accent); text-align:center }
.queue li span,.studio article label > span { min-width:0; overflow:hidden; white-space:nowrap; text-overflow:ellipsis }
.queue li button { padding:0; height:32px; width:32px; background:none; border:0 }
.queue li button:disabled { opacity:.25 }
.queue li button:enabled:hover { background:var(--soft) }
.studio article:has(input:checked) { background:#b793ff10; border-radius:10px }
.studio article label > span small { white-space:normal }
.studio .remote-group {
  padding: 12px 16px;
  margin: 12px 0;
}
.studio .job {
  font-size: 13px;
}
.studio svg {
  height: 16px;
  width: 16px;
}
.studio input[type='checkbox'] {
  width: 16px;
  height: 16px;
  flex: none;
  accent-color: #aa6caf;
}
.studio .pub {
  overflow-wrap: anywhere;
}
.studio video {
  width: 100%;
  max-height: 42vh;
  background: black;
  border-radius: 10px;
}
.studio pre {
  white-space: pre-wrap;
  font: inherit;
}
.studio progress {
  accent-color: #aa6caf;
}
</style>
