<script setup>
import { computed, reactive } from 'vue'
const props = defineProps({ nested: String, data: Object, exclude: { type: Array, default: () => [] } })
const labels = {
  engine: '录制引擎',
  danmu: '录制弹幕',
  deleteFilesAfterUpload: '上传后删除文件',
  outputFolder: '保存目录',
  outputFileName: '文件名模板',
  outputFileFormat: '输出格式',
  outputFileExtension: '扩展名',
  minPartSize: '最小分段大小',
  maxPartSize: '最大分段大小',
  maxPartDuration: '最长分段时间',
  maxConcurrentDownloads: '最大并发下载',
  maxConcurrentUploads: '最大并发上传',
  maxDownloadRetries: '下载重试次数',
  downloadRetryDelay: '重试间隔',
  downloadCheckInterval: '开播检查间隔',
  tlsVerification: '验证 TLS',
  douyinConfig: '抖音',
  twitchConfig: 'Twitch',
  douyuConfig: '斗鱼',
  huyaConfig: '虎牙',
  weiboConfig: '微博',
  pandaTvConfig: 'PandaTV',
  cookies: 'Cookie',
  quality: '画质',
  sourceFormat: '流格式',
  fetchDelay: '请求间隔',
  partedDownloadRetry: '分段下载重试',
  maxBitRate: '最大码率',
  enableFlvFix: '修复 FLV',
  enableFlvDuplicateTagFiltering: '过滤重复标签',
  combineTsFiles: '合并 TS',
  useBuiltInSegmenter: '内置分段器',
  exitDownloadOnError: '出错结束下载',
  engineConfig: '引擎参数',
  downloadConfig: '录制选项',
}
Object.assign(labels, {
  primaryCdn: '首选 CDN',
  cdn: 'CDN',
  forceOrigin: '强制原画',
  useMobileApi: '移动端 API',
  skipAds: '跳过广告',
  authToken: '授权令牌',
  twitchProxyPlaylist: '播放列表代理',
  twitchProxyPlaylistExclude: '排除代理频道',
  twitchProxyPlaylistFallback: '代理失败时回退',
  maxBitRate: '最大码率 · kbps',
  downloadCheckInterval: '开播检查间隔 · 秒',
  fetchDelay: '平台轮询间隔 · 秒',
  downloadRetryDelay: '下播检查延迟 · 秒',
  partedDownloadRetry: '分段重试间隔 · 秒',
  onPartedDownload: '分段完成后',
  onStreamingFinished: '下播后',
})
const actions = { command: '执行命令', rclone: 'Rclone', copy: '复制', move: '移动', remove: '删除' }
const keys = computed(() =>
  Object.keys(props.data).filter(
    (k) =>
      !['id', 'type', 'isInherited', 'outputFileExtension'].includes(k) && !props.exclude.includes(k),
  ),
)
const platform = computed(() => props.nested?.replace('Config', '').toLowerCase() || props.data.type)
const qualities = {
  douyin: ['origin', 'uhd', 'hd', 'sd', 'ld', 'md', 'ao'],
  douyu: [0, 8, 4, 3, 2, 1],
  pandatv: ['best', '1080p', '720p', '480p', '360p', '160p'],
}
qualities.twitch = [...qualities.pandatv, 'audio_only']
const options = computed(() => ({
  quality: qualities[platform.value],
  outputFileFormat: ['mp4', 'avi', 'mov', 'mkv', 'flv', 'ts'],
  sourceFormat: ['flv', 'hls'],
  primaryCdn: ['AL', 'AL13', 'HS', 'HW', 'HW16', 'HY', 'HYZJ', 'TX', 'TX15', 'WS'],
  cdn: ['ws-h5', 'tctc-h5', 'tct-h5', 'ali-h5', 'hw-h5', 'hs-h5'],
}))
const qualityName = {
  origin: '原画',
  uhd: '超清',
  hd: '高清',
  sd: '标清',
  ld: '流畅',
  md: '极速',
  ao: '仅音频',
  best: '原画',
  audio_only: '仅音频',
  0: '原画',
  8: '超清 8M',
  4: '超清',
  3: '高清',
  2: '标清',
  1: '流畅',
}
const sizes = { B: 1, KB: 1024, MB: 1048576, GB: 1073741824 }
const units = {
  minPartSize: sizes,
  maxPartSize: sizes,
  maxPartDuration: { 秒: 1, 分钟: 60, 小时: 3600, 天: 86400 },
}
const factors = reactive({})
for (const [k, t] of Object.entries(units))
  factors[k] =
    Object.values(t)
      .filter((n) => n <= props.data[k])
      .pop() || 1
function setUnit(k, f) {
  if (props.data[k] != null) props.data[k] = Math.round((props.data[k] * f) / factors[k])
  factors[k] = f
}
function cookies(k, v) {
  const entries = v
    .split(/[;\r\n]+/)
    .map((x) => x.trim())
    .filter(Boolean)
  props.data[k] = entries.length ? entries.join('; ') + ';' : null
}
function add(k, type) {
  const a = { type, enabled: true }
  if (type === 'command') Object.assign(a, { program: '', args: [] })
  if (type === 'rclone') Object.assign(a, { rcloneOperation: 'copy', remotePath: '', args: [] })
  if (['copy', 'move'].includes(type)) a.destination = ''
  ;(props.data[k] ??= []).push(a)
}
</script>
<template>
  <div class="rec-fields">
    <template v-for="k in keys" :key="k">
      <details v-if="k === 'onPartedDownload' || k === 'onStreamingFinished'">
        <summary>{{ labels[k] }} · {{ data[k]?.length || 0 }}</summary>
        <div v-for="(a, i) in data[k]" :key="i" class="action">
          <div class="bar">
            <label class="tick"
              ><input type="checkbox" v-model="a.enabled" />{{ actions[a.type] }}</label
            >
            <button
              type="button"
              :disabled="!i"
              @click="data[k].splice(i - 1, 0, ...data[k].splice(i, 1))"
            >
              上移
            </button>
            <button type="button" @click="data[k].splice(i, 1)">移除</button>
          </div>
          <label v-if="a.type === 'command'">程序<input required v-model="a.program" /></label>
          <template v-if="a.type === 'rclone'"
            ><label>操作<input required minlength="3" v-model="a.rcloneOperation" /></label
            ><label>远程路径<input required v-model="a.remotePath" /></label
          ></template>
          <label v-if="['move', 'copy'].includes(a.type)"
            >目标目录<input required v-model="a.destination"
          /></label>
          <template v-if="['command', 'rclone'].includes(a.type)">
            <div v-for="(_, n) in a.args" :key="n" class="bar">
              <input v-model="a.args[n]" /><button type="button" @click="a.args.splice(n, 1)">
                移除
              </button>
            </div>
            <button type="button" @click="(a.args ??= []).push('')">添加参数</button></template
          >
        </div>
        <div class="bar">
          <button type="button" v-for="(label, type) in actions" :key="type" @click="add(k, type)">
            ＋ {{ label }}
          </button>
        </div>
      </details>
      <details v-else-if="data[k] && typeof data[k] === 'object' && !Array.isArray(data[k])">
        <summary>{{ labels[k] || k }}</summary>
        <RecFields :data="data[k]" :nested="k" />
      </details>
      <label v-else-if="k === 'cookies'" class="wide"
        >Cookie<textarea
          rows="4"
          autocomplete="off"
          spellcheck="false"
          :value="data[k]"
          @input="data[k] = $event.target.value || null"
          @blur="cookies(k, $event.target.value)"
        />
      </label>
      <label v-else-if="k === 'danmu' && data.type"
        >录制弹幕<select v-model="data[k]">
          <option :value="null">继承</option>
          <option :value="true">开启</option>
          <option :value="false">关闭</option>
        </select></label
      >
      <label v-else-if="typeof data[k] === 'boolean'" class="tick"
        ><input type="checkbox" role="switch" v-model="data[k]" />{{ labels[k] || k }}</label
      >
      <label v-else-if="!Array.isArray(data[k])"
        >{{ labels[k] || k }}
        <select v-if="options[k]" v-model="data[k]">
          <option v-if="data.type || k === 'sourceFormat' || data[k] == null" :value="null">默认</option>
          <option
            v-for="v in new Set([...options[k], data[k]].filter((x) => x != null))"
            :value="v"
            :key="v"
          >
            {{ k === 'quality' ? (qualityName[v] ?? v) : v }}
          </option>
        </select>
        <span class="measure" v-else-if="units[k]">
          <input
            type="number"
            min="0"
            step="any"
            :required="k !== 'maxPartDuration'"
            :value="data[k] == null ? '' : data[k] / factors[k]"
            @input="
              data[k] =
                $event.target.value === '' ? null : Math.round($event.target.valueAsNumber * factors[k])
            "
          />
          <select :value="factors[k]" @change="setUnit(k, +$event.target.value)">
            <option v-for="(f, name) in units[k]" :value="f" :key="name">{{ name }}</option>
          </select></span
        >
        <input
          v-else-if="
            typeof data[k] === 'number' || /Interval|Delay|Retry|Retries|Rate|^maxConcurrent/.test(k)
          "
          type="number"
          :min="k === 'maxBitRate' ? 1000 : nested ? 0 : 1"
          :required="!nested && !data.type"
          :value="data[k]"
          @input="data[k] = $event.target.value === '' ? null : $event.target.valueAsNumber"
        />
        <input
          v-else
          type="text"
          :required="!nested && !data.type"
          autocomplete="off"
          :value="data[k]"
          @input="data[k] = $event.target.value || (k === 'authToken' && nested ? '' : null)"
        />
      </label>
    </template>
  </div>
</template>
<style scoped>
.rec-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.wide,
details {
  grid-column: 1/-1;
}
textarea {
  resize: vertical;
  field-sizing: content;
  min-height: 6em;
  overflow-wrap: anywhere;
}
details,
.action {
  padding: 12px 0;
  border-top: 1px solid var(--line);
}
summary {
  cursor: pointer;
  font-weight: 600;
  margin-bottom: 8px;
}
.measure {
  display: flex;
  gap: 5px;
}
.measure input {
  min-width: 0;
}
.measure select {
  width: 90px;
}
.tick input[role='switch'] {
  appearance: none;
  width: 34px;
  height: 19px;
  border-radius: 12px;
  background: #b5abb5;
  padding: 3px;
  cursor: pointer;
}
.tick input:checked {
  background: #aa6caf;
}
.tick input:before {
  content: '';
  display: block;
  background: white;
  width: 13px;
  height: 13px;
  border-radius: 50%;
}
.tick input:checked:before {
  transform: translateX(15px);
}
</style>
