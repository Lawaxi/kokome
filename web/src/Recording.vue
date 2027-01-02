<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { api, editor, owner, toggle, fail } from './base'
import {
  FolderOpen,
  MessagesSquare,
  Radio,
  SlidersHorizontal,
  RefreshCw,
  ArrowUp,
  ArrowDown,
  Trash2,
  Download,
  Play,
} from 'lucide-vue-next'
import BiliPost from './BiliPost.vue'
import { Send } from 'lucide-vue-next'
import RecRemote from './RecRemote.vue'
const sections = [
  ['本地录播管理', FolderOpen],
  ['本地直播弹幕管理', MessagesSquare],
  ['B 站投稿', Send],
  ['主播列表', Radio],
  ['设置', SlidersHorizontal],
]
const postKey = ref(0)
const tab = ref(0),
  list = ref([]),
  chosen = ref([]),
  xmlChosen = ref([]),
  jobs = ref([]),
  filter = ref(''),
  info = ref({}),
  draft = ref(null),
  preview = ref(),
  busy = ref(false),
  video = ref()
watch(owner, (ok) => {
  if (!ok) {
    tab.value = 0
    close()
  }
})
const prefix = '/recording'
const url = (f) => '/api/recording/file?ref=' + encodeURIComponent(f.ref)
const comments = computed(() => tab.value === 1)
const selected = computed({
  get: () => comments.value ? xmlChosen.value : chosen.value,
  set: value => { (comments.value ? xmlChosen : chosen).value = value },
})
watch(tab, () => { filter.value = '' })
const shown = computed(() =>
  (comments.value ? info.value.comments || [] : list.value).filter((f) => f.name.toLowerCase().includes(filter.value.toLowerCase())),
)
const localJobs = computed(() => jobs.value.filter((j) => j.op !== 'upload'))
const running = computed(() => jobs.value.some((j) => j.state === 'running'))
let timer
async function load() {
  if (!editor.value) return
  info.value = await api(prefix + '/files')
  list.value = info.value.items
  for (const [selection, rows] of [[chosen, list.value], [xmlChosen, info.value.comments || []]]) {
    const byRef = new Map(rows.map(f => [f.ref, f]))
    selection.value = selection.value.map(o => byRef.get(o.ref)).filter(Boolean)
  }
  await progress(false)
}
async function progress(reload = true) {
  const was = running.value
  jobs.value = (await api(prefix + '/jobs')).items
  if (was && !running.value && reload) await load()
}
onMounted(() => {
  load().catch(fail)
  timer = setInterval(() => {
    if (editor.value && !document.hidden && tab.value <= 2) progress().catch(fail)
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
})
function move(i, delta) {
  const a = chosen.value
  a.splice(i + delta, 0, a.splice(i, 1)[0])
}
async function remove(files) {
  if (busy.value || !files.length) return
  const target = files.length === 1 ? '「' + files[0].name + '」' : '选中的 ' + files.length + ' 个文件'
  if (!confirm('永久删除' + target + '？' + (comments.value ? '录播不受影响。' : '同名弹幕会保留。'))) return
  busy.value = true
  try {
    await api(prefix + '/remove', { refs: files.map(f => f.ref) })
  } finally {
    busy.value = false
    await load()
  }
}
const missingXml = computed(() => draft.value?.files.filter(ref =>
  !list.value.some(f => f.ref === ref && f.xmlRef)) || [])
function open(op, files) {
  const f = files[0]
  draft.value = {
    op,
    files: files.map((x) => x.ref),
    start: '',
    end: '',
    exact: false,
    merge_xml: false,
    delete_sources: false,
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
  b < 1048576 ? (b / 1024).toFixed(1) + ' KB' : b >= 1073741824 ? (b / 1073741824).toFixed(2) + ' GB' : (b / 1048576).toFixed(1) + ' MB'
</script>
<template>
  <div v-if="editor" class="studio">
    <aside>
      <h2>录播上传</h2>
      <template v-for="([label, icon], i) in sections" :key="label"
        ><button v-if="i < 2 || owner" :class="{ current: tab === i }" @click="tab = i">
          <component :is="icon" />{{ label }}
        </button></template
      >
    </aside>
    <section v-if="tab < 2" :key="tab" class="desk scroll">
      <div class="bar">
        <h2>{{ sections[tab][0] }}</h2>
        <span>{{ shown.length }} 个文件</span
        ><input aria-label="搜索文件" type="search" v-model="filter" /><button
          aria-label="刷新"
          @click="load"
        >
          <RefreshCw />
        </button>
      </div>
      <p v-if="info.mounted === false">未找到录制目录</p>
      <details v-if="!comments && localJobs.length" :open="running || localJobs[0].state !== 'done'">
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
      <div class="bar actions">
        <b>已选 {{ selected.length }}</b>
        <button :disabled="!selected.length" @click="selected = []">清空</button>
        <button :disabled="busy || running || !selected.length || selected.some(f => !f.delete)"
          @click="remove(selected)">批量删除</button>
        <template v-if="owner && !comments">
          <button :disabled="chosen.length < 2 || running" @click="open('merge', chosen)">合并</button>
          <button class="primary" :disabled="!chosen.length" @click="tab = 2">去投稿</button>
        </template>
      </div>
      <div class="order" v-if="!comments && chosen.length > 1">
        <div v-for="(f, i) in chosen" :key="f.ref" class="bar">
          <b>P{{ i + 1 }}</b
          ><span>{{ f.name }}</span
          ><button :disabled="i === 0" @click="move(i, -1)" aria-label="上移"><ArrowUp /></button
          ><button :disabled="i === chosen.length - 1" @click="move(i, 1)" aria-label="下移">
            <ArrowDown />
          </button>
        </div>
      </div>
      <article v-for="f in shown" :key="f.ref">
        <label
          ><input
            type="checkbox"
            :checked="selected.includes(f)"
            @change="selected = toggle(selected, f)"
          /><span
            >{{ f.name
            }}<small
              >{{ f.date }} {{ f.start_time }}　{{ size(f.size) }}　{{ comments ? f.ref.slice(0, -f.name.length) : '' }}</small
            ></span
          ></label
        >
        <button v-if="!comments" @click="open('clip', [f])"><Play />预览 / 切片</button>
        <a :href="url(f) + '&download=1'" aria-label="下载"><Download /></a>
        <a v-if="f.xmlRef" :href="url({ref:f.xmlRef}) + '&download=1'" aria-label="下载同名弹幕"><Download />XML</a>
        <button v-if="f.delete" :disabled="running || busy" aria-label="删除" @click="remove([f])">
          <Trash2 />
        </button>
      </article>
    </section>
    <KeepAlive v-if="owner" :max="1"
      ><BiliPost
        v-if="tab === 2 && info.items"
        :key="postKey"
        v-model:chosen="chosen"
        :info="info"
        :jobs="jobs"
        :running="running"
        :busy="busy"
        @back="tab = 0"
        @run="run"
    /></KeepAlive>
    <RecRemote v-if="owner && tab > 2" :key="tab" :settings="tab === 4" />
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
            <a v-if="preview.xmlRef" :href="url({ref:preview.xmlRef}) + '&download=1'">下载弹幕 XML</a>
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
          <label class="tick"><input type="checkbox" v-model="draft.exact" />统一编码</label>
          <label class="tick"><input type="checkbox" v-model="draft.merge_xml" :disabled="!!missingXml.length && !draft.merge_xml" />合并对应字幕</label>
          <small v-if="missingXml.length">缺少同名 XML，无法合并字幕：{{ missingXml.map(x => x.split('/').pop()).join('、') }}</small>
          <label class="tick"><input type="checkbox" v-model="draft.delete_sources" />删除原文件</label>
          <small v-if="draft.delete_sources">合并成功后永久删除所选视频{{ draft.merge_xml ? '及对应 XML' : '，保留原 XML' }}。</small></template
        >
        <button class="primary" :disabled="busy || running || (draft.merge_xml && missingXml.length)">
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
  grid-template-columns: 200px minmax(0, 1fr);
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
.studio .order,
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
.studio .actions {
  position: sticky;
  top: 0;
  background: var(--bg, #fde3ef);
  z-index: 1;
  padding: 10px 0;
}
.studio .actions b {
  margin-right: auto;
}
.studio .order,
.studio .remote-group {
  padding: 12px 16px;
  margin: 12px 0;
}
.studio .job,
.studio .order {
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
 .studio article a{display:inline-flex;align-items:center;gap:4px;min-height:36px;padding:0 6px}
@media(max-width:960px){
  .studio{grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr);gap:6px}
  .studio aside{flex-direction:row;overflow-x:auto;gap:4px;border:0;border-bottom:1px solid var(--line);padding:0 0 5px}
  .studio aside h2{display:none}
  .studio aside button{flex:none;padding:10px;gap:5px}
  .studio .desk{padding:6px 2px calc(48px + env(safe-area-inset-bottom));overflow-wrap:anywhere}
  .studio .post-grid,.studio .rec-fields,.studio .cols{grid-template-columns:minmax(0,1fr)}
  .studio .post-grid>*,.studio :is(label,input,select,textarea){min-width:0;max-width:100%}
  .studio .bar,.studio article{gap:7px}
  .studio article{flex-wrap:wrap;padding:10px 3px;justify-content:flex-end}
  .studio article label,.studio article .identity{flex:1 0 100%}
  .studio .bar h2{flex:1 0 100%;margin:0;font-size:18px}
  .studio .bar input[type=search]{width:48%}
  .studio .bar button,.studio article button{padding:8px;font-size:13px;min-height:38px}
  .studio .actions{gap:4px;font-size:12px}
  .studio .actions button{padding-inline:6px}
  .studio .remote-group{padding:12px}
  .studio .bar.job span{flex-basis:100%}
  .studio .bar.job progress{max-width:100%}
}
</style>
