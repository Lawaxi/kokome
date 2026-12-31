<script setup>
import { ref, computed, onMounted } from 'vue'
import { api, editor, toggle } from './base'
import { members } from './data'
import { siSinaweibo, siBilibili, siXiaohongshu, siTiktok, siNeteasecloudmusic } from 'simple-icons'
import { Link, Plus, Pencil, Trash2, ArrowUp, ArrowDown } from 'lucide-vue-next'

const platforms = {
  weibo: ['微博', siSinaweibo], bilibili: ['B站', siBilibili], xiaohongshu: ['小红书', siXiaohongshu],
  douyin: ['抖音', siTiktok], netease: ['网易云音乐', siNeteasecloudmusic],
}
const all = ref([]), majorOnly = ref(false), opened = ref({}), failed = ref(false)
const years = computed(() => {
  const map = new Map()
  for (const e of [...all.value].sort((a, b) => b.date.localeCompare(a.date))) {
    if (majorOnly.value && e.level !== 'major') continue
    const y = e.date.slice(0, 4)
    if (!map.has(y)) map.set(y, [])
    map.get(y).push(e)
  }
  return [...map]
})
const isOpen = (y) => opened.value[y] ?? true
const guests = [
  { id: 'yunquan', name: '云犬' }, { id: 'xiaozhou', name: '小州' },
  { id: 'chudai', name: '初代' }, { id: 'juju', name: '皮皮猪！JuJu' },
  { id: 'tuzi', name: '兔子' },
]
const cast = [...members, ...guests]
const who = (e) => cast.filter((m) => e.members?.includes(m.id))
const md = (d) => d.slice(5).replace('-', '.')
// 进入视口时长出来
const vGrow = {
  mounted(el) {
    const io = new IntersectionObserver(([x]) => x.isIntersecting && (el.classList.add('in'), io.disconnect()))
    io.observe(el)
  },
}
onMounted(async () => {
  try { all.value = (await api('/events')).events } catch { failed.value = true }
})
const draft = ref(null), saving = ref(false), error = ref('')
function edit(event) {
  error.value = ''
  draft.value = event ? JSON.parse(JSON.stringify(event)) :
    { date: '', level: 'minor', title: '', place: '', members: [], links: [] }
}
function move(index, offset) {
  const links = draft.value.links
  links.splice(index + offset, 0, links.splice(index, 1)[0])
}
async function save() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const item = draft.value
    const { event } = await api(item.id ? '/events/' + encodeURIComponent(item.id) : '/events', item)
    const index = all.value.findIndex(e => e.id === event.id)
    if (index < 0) all.value.unshift(event)
    else all.value[index] = event
    opened.value[event.date.slice(0, 4)] = true
    if (event.level === 'minor') majorOnly.value = false
    draft.value = null
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <div class="page scroll events">
    <h1>活动</h1>
    <button v-if="editor && !failed" class="add-event" @click="edit()"><Plus />添加活动</button>
    <button class="bloom" :class="{ on: majorOnly }" role="switch" :aria-checked="majorOnly" aria-label="只看大事件" @click="majorOnly = !majorOnly">
      <svg viewBox="-50 -50 100 100" aria-hidden="true">
        <path class="stem" d="M0 44C-6 28 6 16 0 0" />
        <g v-for="(m, n) in members" :key="m.id" :class="m.id" :style="{ '--n': n }">
          <path class="petal" d="M0 0C-17 -10 -18 -36 -6 -38L0 -32L6 -38C18 -36 17 -10 0 0Z" />
        </g>
        <circle r="6" />
      </svg>
    </button>
    <p v-if="failed">活动读取失败,请刷新重试</p>
    <section v-for="[y, list] in years" :key="y">
      <button class="year" :aria-expanded="isOpen(y)" @click="opened[y] = !isOpen(y)">
        {{ y }}<small>{{ list.length }} 件 {{ isOpen(y) ? '收起' : '展开' }}</small>
      </button>
      <ol v-if="isOpen(y)">
        <li v-for="e in list" :key="e.id" v-grow :class="e.level">
          <time :datetime="e.date">{{ md(e.date) }}</time>
          <i class="bud"><img v-if="e.level === 'major'" src="/butterfly.png" alt="大事件" /></i>
          <div>
            <h2>{{ e.title || e.place }}<small v-if="e.title && e.place">{{ e.place }}</small></h2>
            <div class="extra">
            <p class="cast">
              <template v-for="m in who(e)" :key="m.id">
                <span v-if="guests.includes(m)" :class="m.id"><i />{{ m.name }}</span>
                <router-link v-else :to="'/member/' + m.id" :class="m.id"><i />{{ m.name }}</router-link>
              </template>
            </p>
            <p v-if="e.links?.length" class="links">
              <a v-for="(l, n) in e.links" :key="n" :href="l.url" target="_blank" rel="noopener"
                :title="l.label || platforms[l.platform]?.[0]" :aria-label="l.label || platforms[l.platform]?.[0] || '链接'">
                <svg v-if="platforms[l.platform]" viewBox="-6 -6 36 36" :style="{ color: '#' + platforms[l.platform][1].hex }">
                  <circle cx="12" cy="12" r="18" fill="currentColor" /><path :d="platforms[l.platform][1].path" fill="white" />
                </svg>
                <Link v-else />
              </a>
            </p>
            <button v-if="editor" class="icon edit-event" :aria-label="'编辑活动 ' + e.title" @click="edit(e)"><Pencil /></button>
            </div>
          </div>
        </li>
      </ol>
    </section>
    <SiteCredit />
  </div>
  <Modal v-if="draft && editor" :title="draft.id ? '编辑活动' : '添加活动'" @close="!saving && (draft = null)">
    <form @submit.prevent="save">
      <div class="event-fields">
        <label>日期<input type="date" v-model="draft.date" required min="1000-01-01" max="9999-12-31" /></label>
        <label>类型<select v-model="draft.level"><option value="minor">普通活动</option><option value="major">大事件</option></select></label>
      </div>
      <label>标题<input v-model.trim="draft.title" maxlength="300" /></label>
      <label>地点<input v-model.trim="draft.place" maxlength="200" /></label>
      <div>成员
        <div class="flex wrap">
          <button v-for="m in cast" :key="m.id" type="button" class="speaker"
            :class="[m.id, { chosen: draft.members.includes(m.id) }]" :aria-pressed="draft.members.includes(m.id)"
            @click="draft.members = toggle(draft.members, m.id)"><i />{{ m.name }}</button>
        </div>
      </div>
      <div class="link-tools">相关链接
        <button type="button" @click="draft.links.push({ platform: 'weibo', label: '', url: '' })"><Plus />添加链接</button>
      </div>
      <div class="event-link" v-for="(link, n) in draft.links" :key="n">
        <div class="link-tools">
          <select aria-label="平台" v-model="link.platform">
            <option v-for="(platform, key) in platforms" :key="key" :value="key">{{ platform[0] }}</option>
            <option value="other">其他</option>
          </select>
          <button type="button" class="icon" aria-label="上移" :disabled="!n" @click="move(n, -1)"><ArrowUp /></button>
          <button type="button" class="icon" aria-label="下移" :disabled="n === draft.links.length - 1" @click="move(n, 1)"><ArrowDown /></button>
          <button type="button" class="icon" aria-label="移除链接" @click="draft.links.splice(n, 1)"><Trash2 /></button>
        </div>
        <label>名称<input v-model.trim="link.label" maxlength="100" /></label>
        <label>网址<input type="url" required maxlength="2048" v-model.trim="link.url" /></label>
      </div>
      <p role="alert" v-if="error">{{ error }}</p>
      <button class="primary" :disabled="saving">保存</button>
    </form>
  </Modal>
</template>
<style scoped>
.events { text-align: left }
.events > * { max-width: 780px; margin-inline: auto }
h1 { text-align: center }
.filter { display: flex; justify-content: center; gap: 8px }
section { position: relative }
.year { position: sticky; top: -8px; z-index: 2; display: flex; width: 100%; justify-content: flex-start; align-items: baseline; gap: 14px; margin: 22px 0 0; padding: 8px 0; border: 0; border-bottom: 1px solid var(--line); border-radius: 0; background: var(--bg); font: 500 40px var(--serif); color: var(--accent) }
.year small { font-size: 12px; color: var(--muted) }
ol { list-style: none; margin: 0; padding: 0 }
li { display: grid; grid-template-columns: 62px 56px minmax(0, 1fr); align-items: start; padding: 9px 0; position: relative; opacity: 0; translate: 0 18px; transition: opacity .5s, translate .5s }
li.in { opacity: 1; translate: 0 }
/* 茎 */
li::before { content: ''; position: absolute; left: 89px; top: 0; bottom: 0; border-left: 1.5px solid color-mix(in srgb, var(--accent) 45%, transparent) }
time { font: 500 15px var(--serif); color: var(--muted); line-height: 24px }
.bud { position: relative; height: 24px }
/* 叶子:左右交替 */
.minor .bud::after { content: ''; position: absolute; left: 29px; top: 4px; width: 17px; height: 11px; border-radius: 0 100% 0 100%; background: var(--grad); opacity: .65 }
.minor:nth-child(even) .bud::after { left: 10px; scale: -1 1 }
.major { padding: 26px 0 }
.major time { font-size: 24px; color: var(--accent); line-height: 32px }
.major .bud::after { content: ''; position: absolute; left: 28px; top: 16px; width: 30px; height: 14px; border-bottom: 1.5px solid var(--accent); border-radius: 0 0 0 100% }
.bud img { position: absolute; left: 8px; top: -14px; width: 40px; z-index: 1; transform-origin: 30% 80% }
.major.in img { animation: flap 1.2s .2s 2 }
@keyframes flap { 50% { transform: scaleX(.55) } }
h2 { margin: 0; font: 400 15px/24px var(--hand); overflow-wrap: anywhere }
.major h2 { font: 600 22px/32px var(--serif) }
.major > div { padding-left: 12px }
.minor > div { padding-left: 12px }
.cast, .links { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 5px 0 0; font-size: 12px }
.yunquan { --dot: #272632 }
.xiaozhou { --dot: #fa84b4 }
.chudai { --dot: #e2444d }
.juju, .tuzi { --dot: var(--muted) }
.cast span, .cast a { display: flex; align-items: center; gap: 3px; color: var(--fg) }
.cast i { width: 10px; height: 9px; background: var(--dot); mask: var(--heart) }
.links a { display: flex; align-items: center; gap: 5px; color: var(--muted) }
.links b { display: grid; place-items: center; width: 19px; height: 19px; border-radius: 50%; background: var(--grad); color: var(--surface); font-size: 11px }
@media (max-width: 760px) {
  li { grid-template-columns: 42px 44px minmax(0, 1fr) }
  li::before { left: 63px }
  .major time { font-size: 17px }
  .major h2 { font-size: 18px; line-height: 28px }
  .minor .bud::after { left: 23px }
  .minor:nth-child(even) .bud::after { left: 4px }
  .major .bud::after { left: 22px; width: 24px }
  .bud img { left: 4px; width: 34px }
}
@media (prefers-reduced-motion: reduce) { li { opacity: 1; translate: none; transition: none } .major.in img { animation: none } }
/* 紧凑排版 */
h2 { display: block }
li { padding: 3px 0 }
.major { padding: 10px 0 }
h2 small { margin-left: 8px; font: 11px var(--hand); color: var(--muted); opacity: .7; white-space: nowrap }
.extra { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 16px }
.cast, .links { margin: 0; gap: 2px 8px; font-size: 11px; line-height: 20px }
.links b { width: 17px; height: 17px; font-size: 10px }
.minor > div { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; column-gap: 14px }
.minor h2 { flex: 1 1 260px; font-size: 14px }
.minor .links span { display: none }
.major h2 { font-size: 19px; line-height: 30px }
.major time { font-size: 21px; line-height: 30px }
.major .bud img { width: 34px; top: -10px; left: 12px }
@media (max-width: 760px) {
  .major h2 { font-size: 16px; line-height: 24px }
  .major time { font-size: 16px; line-height: 24px }
  .minor h2 { flex-basis: 100%; line-height: 21px }
  .minor > div { justify-content: flex-start }
  .links span { display: none }
  .bud img, .major .bud img { width: 30px; left: 6px }
}
/* 舒展一些,去掉横线 */
li { padding: 11px 0 }
.major { padding: 20px 0 }
.year { border-bottom: 0 }
/* 花苞开关:合拢是叶(全部),盛开是花(只看大事件) */
.bloom { display: flex; flex-direction: column; align-items: center; gap: 2px; margin: 0 auto; padding: 4px 16px; border: 0; background: none }
.bloom:hover { background: none }
.bloom svg { width: 76px; height: 76px; overflow: visible }
.bloom span { font: 13px var(--serif); letter-spacing: .15em; color: var(--muted) }
.stem { fill: none; stroke: var(--accent); stroke-width: 2 }
.bloom g { transform: translateY(calc(var(--n) * 8px - 8px)) rotate(calc((var(--n) - 2) * 4deg)); transition: transform .7s calc(var(--n) * 50ms) cubic-bezier(.3, 1.5, .5, 1) }
.petal { fill: var(--accent); opacity: .5; transform: rotate(calc(90deg - 180deg * var(--odd, 0))) scale(.45); transition: transform .7s calc(var(--n) * 50ms) cubic-bezier(.3, 1.5, .5, 1), fill .5s, opacity .5s }
.bloom g:nth-of-type(even) .petal { --odd: 1 }
.bloom circle { fill: var(--surface); transform: scale(0); transition: transform .4s }
.bloom.on g { transform: rotate(calc(var(--n) * 72deg)) }
.bloom.on .petal { fill: var(--dot); opacity: .9; transform: none }
.bloom.on circle { transform: scale(1); transition-delay: .35s }
@media (prefers-reduced-motion: reduce) { .bloom * { transition: none !important } }
/* 平台图标;年份不加底色,随页面滚动 */
.links svg { width: 22px; height: 22px }
.year { position: static; background: none }
.year:hover { background: none }
.add-event { margin: 0 auto 8px }
.edit-event { color: var(--muted); background: transparent; border: none; padding: 5px }
.edit-event svg { width: 14px; height: 14px }
.event-fields { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 10px }
.event-fields label { min-width: 0 }
.event-link { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; border-top: 1px solid var(--line); padding-top: 12px }
.link-tools { display: flex; justify-content: space-between; align-items: center; gap: 6px }
.link-tools button { flex: none }
h2 small { white-space: normal }
/* 署名固定排在内容最后,和原创曲页一致 */
.events.page { display: flex; flex-direction: column; padding-bottom: 0 }
.events.page > * { width: 100%; flex-shrink: 0 }
.events.page > .bloom, .events.page > .add-event { width: auto; align-self: center }
.events .site-credit { display: flex; margin-top: auto; padding-top: 36px }
</style>
