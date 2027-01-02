<script setup>
import { ref, computed, watch, onUnmounted, onActivated, onDeactivated } from 'vue'
import { api, state, person, toggle } from './base'
import { ArrowUp, ArrowDown, X } from 'lucide-vue-next'
const props = defineProps({ info: Object, jobs: Array, busy: Boolean, running: Boolean })
const emit = defineEmits(['back', 'run'])
const chosen = defineModel('chosen')
const history = computed(() => props.jobs.filter((j) => j.op === 'upload'))
const labels = ref({}),
  drag = ref(-1),
  tag = ref(''),
  custom = ref(null)
const people = { qianqian: '千', moli: '茉', ahua: '花', dengdeng: '等', xueji: '姬', chenzai: '', camera: '' }
const zones = {
  20: '宅舞',
  154: '舞蹈综合',
  198: '街舞',
  199: '明星舞蹈',
  200: '国风舞蹈',
  201: '手势·手影·指舞',
  156: '舞蹈教程',
  3: '音乐',
  5: '娱乐',
  160: '生活',
  36: '知识',
  4: '游戏',
}
const draft = ref({
  op: 'upload',
  tags: ['见习魔女kokome', '地下偶像', '直播', '排练'],
  tid: 20,
  description: props.info.ad,
  source: props.info.source,
  theme: '',
  mc: '',
  categories: [],
  members: [],
  other: null,
  xml: true,
})
let initialized = ''
watch(
  chosen,
  (fs) => {
    if (!fs.length) {
      initialized = ''
      return
    }
    if (!fs.some(f => f.ref === initialized)) {
      const { title, date, start_time } = fs[0]
      Object.assign(draft.value, { title, date, start_time })
      initialized = fs[0].ref
      custom.value = null
    }
    fs.forEach((f, i) => {
      labels.value[f.ref] ??= (
        f.ref.startsWith('out/') ? f.title || 'P' + (i + 1) : f.name.replace(/\.[^.]+$/, '')
      ).slice(0, 80)
    })
  },
  { immediate: true, deep: true },
)
function move(i, j) {
  if (i < 0 || j < 0 || j >= chosen.value.length) return
  const fs = chosen.value.slice()
  fs.splice(j, 0, fs.splice(i, 1)[0])
  chosen.value = fs
}
const headline = computed(() => {
  const d = draft.value
  const who = Object.keys(people)
    .filter((k) => d.members.includes(k))
    .map((k) => people[k])
    .join('')
  return (
    '见习魔女kokome ' +
    (d.date || '').replaceAll('-', '').slice(2) +
    '《' +
    d.title +
    '》' +
    (d.theme ? '【' + d.theme + '】' : '') +
    (who ? '（' + who + '）' : '')
  )
})
function add() {
  const t = tag.value.trim(),
    tags = draft.value.tags
  if (t && !tags.includes(t) && tags.length < 12) tags.push(t)
  tag.value = ''
}
function submit() {
  add()
  const title = custom.value ?? headline.value
  if (
    !title ||
    title.length > 80 ||
    !draft.value.tags.length ||
    !chosen.value.length ||
    !account.value.logged
  )
    return
  if (confirm('向 B 站提交 ' + chosen.value.length + ' P 稿件？\n' + title))
    emit('run', {
      ...draft.value,
      headline: title,
      files: chosen.value.map((f) => f.ref),
      labels: chosen.value.map((f) => labels.value[f.ref]),
    })
}
const account = ref({}),
  mode = ref(''),
  qr = ref(''),
  status = ref(''),
  cookies = ref({})
let generation = 0,
  timer
function stop() {
  generation++
  clearTimeout(timer)
  qr.value = ''
  status.value = ''
}
onUnmounted(stop)
async function login(kind) {
  stop()
  const id = generation
  mode.value = kind
  if (kind === 'check') account.value = {}
  if (kind === 'cookie') return
  try {
    if (kind === 'qr') {
      const result = await api('/recording/qr', {})
      if (id !== generation) return
      qr.value = result.image
      async function poll() {
        try {
          const v = await api('/recording/qr/poll', { key: result.key })
          if (id !== generation) return
          if (v.done) return login('check')
          status.value = v.scanned ? '已扫码，等待确认' : ''
          timer = setTimeout(poll, 2500)
        } catch (e) {
          if (id === generation) {
            qr.value = ''
            status.value = e.message
          }
        }
      }
      timer = setTimeout(poll, 2500)
      return
    }
    const a = await api(
      '/recording/account',
      kind === 'manual' ? cookies.value : kind === 'logout' ? { logout: true } : undefined,
    )
    if (id !== generation) return
    account.value = a
    cookies.value = {}
    if (!a.logged) return login('qr')
    mode.value = 'ok'
  } catch (e) {
    if (id === generation) {
      mode.value = kind === 'manual' ? 'cookie' : kind === 'qr' ? 'qr' : 'error'
      if (kind === 'check') account.value = {}
      status.value = e.message
    }
  }
}
onDeactivated(stop)
onActivated(() => login('check'))
</script>
<template>
  <section class="desk scroll">
    <div class="bar">
      <h2>B 站投稿</h2>
      <button @click="emit('back')">返回选片</button>
    </div>
    <div class="post-grid">
      <form id="bili-submit" @submit.prevent="submit">
        <div class="remote-group">
          <b>分 P 顺序与名称 · {{ chosen.length }}</b>
          <button type="button" v-if="!chosen.length" @click="emit('back')">选择文件</button>
          <div
            v-for="(f, i) in chosen"
            :key="f.ref"
            draggable="true"
            @dragstart="drag = i"
            @dragend="drag = -1"
            @dragover.prevent
            @drop.prevent="move(drag, i)"
          >
            <small>{{ f.name }}</small>
            <div class="bar">
              <b>P{{ i + 1 }}</b>
              <input v-model.trim="labels[f.ref]" required maxlength="80" />
              <button type="button" @click="move(i, i - 1)" :disabled="!i"><ArrowUp /></button>
              <button type="button" @click="move(i, i + 1)" :disabled="i === chosen.length - 1">
                <ArrowDown />
              </button>
              <button type="button" @click="chosen = chosen.filter((x) => x.ref !== f.ref)">
                <X />
              </button>
            </div>
          </div>
        </div>
        <div v-if="chosen.length" class="remote-group">
          <b>投稿信息</b>
          <div class="cols">
            <label>直播日期<input required type="date" v-model="draft.date" /></label
            ><label>北京时间<input type="time" step="1" v-model="draft.start_time" /></label>
          </div>
          <label>原标题<input required v-model.trim="draft.title" /></label
          ><label>主题<input v-model.trim="draft.theme" /></label>
          <div class="flex wrap">
            <button
              v-for="(_, k) in people"
              :key="k"
              type="button"
              :class="['speaker', k, { chosen: draft.members.includes(k) }]"
              @click="draft.members = toggle(draft.members, k)"
            >
              <i />{{ person(k) }}
            </button>
          </div>
          <div class="flex wrap">
            <button
              v-for="c in state.categories"
              :key="c.code"
              type="button"
              :class="{ primary: draft.categories.includes(c.code) }"
              @click="draft.categories = toggle(draft.categories, c.code)"
            >
              {{ c.label }}
            </button>
          </div>
          <label
            >其他人<select v-model="draft.other">
              <option :value="null">未确认</option>
              <option :value="true">有</option>
              <option :value="false">无</option>
            </select></label
          >
          <label
            >视频标题 · {{ (custom ?? headline).length }} / 80<input
              required
              maxlength="80"
              :value="custom ?? headline"
              @input="custom = $event.target.value"
          /></label>
          <button v-if="custom !== null" type="button" @click="custom = null">恢复自动标题</button>
          <div class="cols">
            <label
              >投稿分区<select v-model="draft.tid">
                <option v-for="(name, id) in zones" :key="id" :value="+id">{{ name }}</option>
              </select></label
            ><label
              >版权<select disabled>
                <option>转载</option>
              </select></label
            >
          </div>
          <label
            >标签 · {{ draft.tags.length }} / 12<input
              v-model="tag"
              maxlength="20"
              @keydown.enter.prevent="add"
              @blur="add"
              :disabled="draft.tags.length >= 12"
          /></label>
          <div class="bar">
            <button type="button" v-for="(t, i) in draft.tags" :key="t" @click="draft.tags.splice(i, 1)">
              {{ t }} ×
            </button>
          </div>
          <label>转载来源<input type="url" required v-model.trim="draft.source" /></label>
          <label>简介<textarea rows="5" maxlength="1800" v-model="draft.description" /></label>
          <label>MC 话题<input maxlength="190" v-model.trim="draft.mc" /></label>
          <label class="tick"
            ><input type="checkbox" v-model="draft.xml" />将同名 XML 作为直播弹幕写入本站</label
          >
        </div>
      </form>
      <div>
        <div class="remote-group">
          <b>B 站登录</b>
          <div v-if="account.logged" class="bar">
            <span>{{ account.name }} · {{ account.uid }}</span
            ><button :disabled="running" @click="login('logout')">退出登录</button>
          </div>
          <template v-else>
            <div class="bar">
              <button :class="{ primary: mode === 'qr' }" @click="login('qr')">扫码登录</button
              ><button :class="{ primary: mode === 'cookie' }" @click="login('cookie')">
                Cookie 登录
              </button>
            </div>
            <form v-if="mode === 'cookie'" @submit.prevent="login('manual')">
              <label v-for="k in ['SESSDATA', 'bili_jct', 'DedeUserID', 'DedeUserID__ckMd5']" :key="k"
                >{{ k }}<input required autocomplete="off" v-model.trim="cookies[k]"
              /></label>
              <button>确认登录</button>
            </form>
            <img v-if="qr" :src="qr" alt="B 站登录二维码" />
            <small>{{ status }}</small><button v-if="mode === 'qr'" @click="login('qr')">
              刷新二维码
            </button>
            <button v-if="mode === 'error'" @click="login('check')">重新验证</button>
          </template>
        </div>
        <button
          form="bili-submit"
          class="primary submit"
          :disabled="
            !account.logged ||
            busy ||
            running ||
            !chosen.length ||
            (!draft.tags.length && !tag.trim()) ||
            (custom ?? headline).length > 80
          "
        >
          提交 B 站稿件
        </button>
        <div class="remote-group">
          <b>上传历史</b>
          <div v-for="j in history" :key="j.id" class="entry">
            {{ j.name }}<small>{{ j.msg }} · {{ j.percent }}%</small>
            <details v-if="j.events?.length" :open="j.state === 'error' || j.state === 'pending'">
              <summary>投稿日志</summary>
              <pre class="post-log" v-for="(line, i) in j.events" :key="i">{{ line }}</pre>
            </details>
            <progress v-if="j.state === 'running'" :value="j.percent" max="100" />
            <router-link v-if="j.bvid" :to="'/watch/' + j.bvid">{{ j.bvid }}</router-link>
            <button
              v-if="j.state === 'pending'"
              :disabled="running || busy"
              @click="emit('run', { op: 'retry', id: j.id })"
            >
              重试入库
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.post-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(252px, 33%);
  gap: 20px;
  overflow-wrap: anywhere;
}
.remote-group {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
}
img {
  width: 100%;
  max-width: 230px;
  margin: auto;
  border-radius: 14px;
}
.bar input {
  min-width: 0;
  flex: 1;
}
.submit,
progress {
  width: 100%;
}
small {
  display: block;
  color: var(--muted);
  margin: 6px 0;
}
.post-log {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 12px;
  margin: 6px 0;
}
.entry {
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
</style>
