<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { api, fail, format } from './base'
import RecFields from './RecFields.vue'
import { RefreshCw, Plus } from 'lucide-vue-next'
const props = defineProps({ settings: Boolean })
const items = ref([]),
  global = ref(),
  draft = ref(),
  busy = ref(false),
  engine = ref(),
  message = ref('')
const kinds = {
  douyin: '抖音',
  huya: '虎牙',
  douyu: '斗鱼',
  twitch: 'Twitch',
  pandatv: 'PandaTV',
  weibo: '微博',
}
const states = ['未开播', '直播中', '非计划时段', '检测中', '录制异常', '已停用', '未找到', '空间不足']
const call = (path, body) => api('/recording/' + path, body)
let timer, feedTimer
const now = ref(Date.now()),
  stats = ref({})
function last(t) {
  if (!t) return '暂无直播记录'
  const seconds = Math.max(0, now.value / 1000 - (t > 1e11 ? t / 1000 : t))
  if (seconds < 60) return '刚刚直播过'
  const [unit, n] = seconds >= 86400 ? ['天', 86400] : seconds >= 3600 ? ['小时', 3600] : ['分钟', 60]
  return Math.floor(seconds / n) + unit + '前直播'
}
let pending = false
async function feed() {
  if (pending || document.hidden) return
  pending = true
  now.value = Date.now()
  try {
    stats.value = (await call('progress')).items
  } catch {
    stats.value = {}
  } finally {
    pending = false
  }
}
const specific = {
  douyin: { quality: null, sourceFormat: null },
  douyu: { quality: null, cdn: null },
  huya: { primaryCdn: null, sourceFormat: null },
  twitch: { authToken: null, quality: null },
  pandatv: { quality: null },
  weibo: { sourceFormat: null },
}
const extra = {
  twitch: {
    skipAds: false,
    twitchProxyPlaylist: null,
    twitchProxyPlaylistExclude: null,
    twitchProxyPlaylistFallback: true,
  },
  huya: { maxBitRate: null, forceOrigin: false, useMobileApi: false },
}
function platformFields(d, old = {}) {
  const type = d.isTemplate ? 'template' : d.platform
  d.downloadConfig = {
    danmu: null,
    outputFolder: null,
    outputFileName: null,
    outputFileFormat: null,
    maxBitRate: null,
    cookies: null,
    onPartedDownload: null,
    onStreamingFinished: null,
    ...specific[type],
    ...old,
    type,
  }
}
function changePlatform() {
  const d = draft.value,
    c = { ...d.downloadConfig }
  for (const key of Object.keys(specific[c.type] || {})) delete c[key]
  platformFields(d, c)
}

function detect() {
  const d = draft.value
  if (d.id || d.isTemplate) return
  try {
    const host = new URL(d.url).hostname
    const type = Object.keys(kinds).find((k) =>
      host.endsWith(k === 'pandatv' ? 'pandalive.co.kr' : k + (k === 'twitch' ? '.tv' : '.com')),
    )
    if (type && type !== d.platform) {
      d.platform = type
      changePlatform()
    }
  } catch {}
}
async function list() {
  items.value = (await call('streamers')).items
}
async function getEngine() {
  engine.value = null
  const g = global.value
  if (!['kotlin', 'ffmpeg', 'streamlink'].includes(g.engine)) return
  const name = g.engine
  const v = await call('engines/' + g.id + '/' + name)
  if (name === g.engine && g === global.value) engine.value = { ...engineDefaults(name), ...v }
}
async function load() {
  if (props.settings) {
    const result = await call('settings')
    result.maxPartDuration ??= null
    for (const key of [
      'douyinConfig',
      'huyaConfig',
      'douyuConfig',
      'twitchConfig',
      'pandaTvConfig',
      'weiboConfig',
    ]) {
      const type = key.replace('Config', '').toLowerCase()
      if (result[key])
        result[key] = {
          cookies: null,
          downloadCheckInterval: null,
          fetchDelay: null,
          partedDownloadRetry: null,
          ...specific[type],
          ...extra[type],
          ...result[key],
        }
    }
    delete result.engineConfig
    global.value = result
    await getEngine()
  } else await list()
}
onMounted(() => {
  load().catch(fail)
  if (!props.settings) {
    feed()
    feedTimer = setInterval(feed, 2500)
  }
  if (!props.settings)
    timer = setInterval(() => {
      if (!document.hidden && !draft.value && !busy.value) list().catch(fail)
    }, 8000)
})
onUnmounted(() => {
  clearInterval(timer)
  clearInterval(feedTimer)
})
function engineDefaults(type) {
  if (!type) return null
  return type === 'kotlin'
    ? { type, enableFlvFix: false, enableFlvDuplicateTagFiltering: false, combineTsFiles: false }
    : { type, useBuiltInSegmenter: false, exitDownloadOnError: false }
}
async function edit(id) {
  const d = id
    ? await call('streamers/' + id)
    : { name: '', url: '', platform: 'douyin', isTemplate: false, state: 0, templateId: 0 }
  d.platform = d.platform?.toLowerCase() || 'douyin'
  platformFields(d, d.downloadConfig)
  if (d.engine) d.engineConfig = {...engineDefaults(d.engine), ...d.engineConfig}
  if (!d.engine || d.engine === 'default') {
    d.engine = null
    delete d.engineConfig
  }
  draft.value = d
}
async function send(path, data) {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    if (path === 'settings' && engine.value)
      await call('engines/' + global.value.id + '/' + global.value.engine, engine.value)
    await call(path, data)
    draft.value = null
    if (!props.settings) await list()
    message.value = '已保存'
  } catch(e) { fail(e) } finally {
    busy.value = false
  }
}
function save() {
  detect()
  const d = JSON.parse(JSON.stringify(draft.value))
  d.downloadConfig.type = d.isTemplate ? 'template' : d.platform
  if (d.isTemplate) {
    d.platform = 'unknown'
    d.url ||= 'https://www.huya.com/' + Date.now()
  }
  if (d.startTime || d.endTime)
    for (const k of ['startTime', 'endTime'])
      d[k] = d[k]?.length === 5 ? d[k] + ':00' : d[k] || '00:00:00'
  if (!d.engine) delete d.engineConfig
  send('streamers', d).catch(fail)
}
function remove(s) {
  if (confirm('从 stream-rec 删除「' + s.name + '」？'))
    send('streamers/' + s.id + '/delete', {}).catch(fail)
}
</script>
<template>
  <section class="desk scroll">
    <div class="bar">
      <h2>{{ settings ? '设置' : '主播列表' }}</h2>
      <small>{{ message }}</small><button aria-label="刷新" @click="load"><RefreshCw /></button
      ><button v-if="!settings" class="primary" @click="edit()"><Plus />添加主播</button>
    </div>
    <template v-if="settings">
      <form
        v-if="global"
        @submit.prevent="send('settings', global)"
        class="remote-group"
        @input="message = ''"
      >
        <label
          >录制引擎<select
            v-model="global.engine"
            @change="
              global.engineConfig = undefined;
              getEngine().catch(fail)
            "
          >
            <option v-for="v in ['ffmpeg', 'kotlin', 'streamlink']" :key="v">{{ v }}</option>
          </select></label
        >
        <RecFields :data="global" :exclude="['engine', 'engineConfig']" />
        <template v-if="engine"
          ><b>{{ global.engine }} · 引擎配置</b><RecFields :data="engine"
        /></template>
        <button class="primary" :disabled="busy || !engine">保存设置</button>
      </form>
    </template>
    <template v-else>
      <article v-for="r in items" :key="r.id">
        <div class="identity">
          <strong>{{ r.name }}</strong>　{{ kinds[r.platform?.toLowerCase()] || r.platform
          }}<small>{{ r.streamTitle || r.url }}</small>
        </div>
        <div class="presence">
          <b :class="{ live: r.state === 1 }">{{ r.isTemplate ? '模板' : states[r.state] || '未知' }}</b>
          <small v-if="!r.isTemplate && r.state === 1 && stats[r.id]"
            >已录制 {{ format(stats[r.id].duration, true) }}</small
          >
          <small
            v-else-if="!r.isTemplate && r.state !== 1"
            :title="r.lastLiveTime ? new Date(r.lastLiveTime * 1000).toLocaleString() : ''"
            >{{ last(r.lastLiveTime) }}</small
          >
        </div>
        <button
          v-if="!r.isTemplate"
          :disabled="busy"
          @click="send('streamers/' + r.id + '/state', { state: r.state === 5 ? 0 : 5 })"
        >
          {{ r.state === 5 ? '启用' : '停用' }}
        </button>
        <button @click="edit(r.id)">编辑</button><button @click="remove(r)">删除</button>
      </article>
      <Modal v-if="draft" :title="draft.id ? '编辑主播' : '添加主播'" @close="draft = null">
        <form @submit.prevent="save">
          <label>名称<input required v-model.trim="draft.name" /></label>
          <label class="tick"
            ><input
              type="checkbox"
              v-model="draft.isTemplate"
              @change="changePlatform"
              :disabled="!!draft.id"
            />设为模板</label
          >
          <template v-if="!draft.isTemplate">
            <label
              >平台<select v-model="draft.platform" @change="changePlatform" :disabled="!!draft.id">
                <option v-for="(v, k) in kinds" :key="k" :value="k">{{ v }}</option>
              </select></label
            >
            <label>直播间<input type="url" required v-model.trim="draft.url" @change="detect" /></label>
            <label
              >录制模板<select v-model="draft.templateId">
                <option :value="0">无</option>
                <option v-for="s in items.filter((i) => i.isTemplate)" :value="s.id" :key="s.id">
                  {{ s.name }}
                </option>
              </select></label
            >
            <label class="tick"
              ><input
                type="checkbox"
                :checked="draft.state !== 5"
                @change="draft.state = $event.target.checked ? 0 : 5"
              />启用监听</label
            >
            <div class="cols">
              <label>开始时间 · 录制端<input type="time" step="1" v-model="draft.startTime" /></label
              ><label>结束时间 · 录制端<input type="time" step="1" v-model="draft.endTime" /></label>
            </div>
          </template>
          <label
            >引擎<select
              v-model="draft.engine"
              @change="draft.engineConfig = engineDefaults(draft.engine)"
            >
              <option :value="null">默认</option>
              <option>ffmpeg</option>
              <option>kotlin</option>
              <option>streamlink</option>
            </select></label
          >
          <RecFields v-if="draft.engineConfig" :key="draft.engine" :data="draft.engineConfig" />
          <RecFields :key="draft.downloadConfig.type" :data="draft.downloadConfig" />
          <button class="primary" :disabled="busy">保存</button>
        </form>
      </Modal>
    </template>
  </section>
</template>
<style scoped>
.identity {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.presence {
  text-align: right;
  min-width: 118px;
}
.live::before {
  content: '● ';
  font-size: 11px;
}
.live {
  color: #258468;
}
</style>
