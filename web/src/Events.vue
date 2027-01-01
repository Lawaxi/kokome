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
const linkName=l=>({'主办方原帖':'主办','团方宣发':'团方','团方总结':'总结','事务所宣发':'事务所'}[l.label] || l.label || platforms[l.platform]?.[0] || '链接')
</script>
<template>
<div class="page scroll events">
<div class="heading">
<h1>活动<em>Events</em></h1>
<button v-if="editor && !failed" class="add-event" aria-label="添加活动" @click="edit()"><Plus/></button>
<button class="bloom" role="switch" :aria-checked="majorOnly" aria-label="重要活动" title="重要活动" @click="majorOnly=!majorOnly"><img src="/butterfly.png" alt=""/></button>
</div>
<p v-if="failed">活动读取失败</p>
<section v-for="[y,list] in years" :key="y" :class="{collapsed:!isOpen(y)}">
<button class="year" :aria-expanded="isOpen(y)" @click="opened[y]=!isOpen(y)">{{y}}<small>{{list.length}} 件</small></button>
<ol :class="{folded:!isOpen(y)}" :inert="!isOpen(y)">
<li v-for="e in isOpen(y)?list:list.slice(0,1)" :key="e.id" v-grow :class="e.level">
<time :datetime="e.date">{{md(e.date)}}</time>
<i class="bud"><img v-if="e.level==='major'" src="/butterfly.png" alt="重要活动"/></i>
<div class="ticket">
<div><h2>{{e.title||e.place}}</h2><p v-if="e.title && e.place">{{e.place}}</p></div>
<span class="stamp" v-if="e.level==='major' && e.title?.includes('生日')">Happy Birthday</span>
<div class="extra">
<p class="cast">
<template v-for="m in who(e)" :key="m.id">
<span v-if="guests.includes(m)" :class="m.id" :title="m.name" :aria-label="m.name"><i aria-hidden="true"/>{{m.name}}</span>
<router-link v-else :to="'/member/'+m.id" :class="m.id" :title="m.name" :aria-label="m.name"><i aria-hidden="true"/>{{m.name}}</router-link>
</template>
</p>
<p class="links"><a v-for="(l,n) in e.links" :key="n" :href="l.url" target="_blank" rel="noopener" :title="l.label || platforms[l.platform]?.[0]" :aria-label="linkName(l)">
<svg v-if="platforms[l.platform]" viewBox="0 0 24 24"><path :d="platforms[l.platform][1].path" fill="currentColor"/></svg><Link v-else/><template v-if="l.platform!=='weibo'">{{linkName(l)}}</template></a></p>
</div>
<button v-if="editor" class="edit-event" :aria-label="'编辑活动 '+e.title" @click="edit(e)"><Pencil/></button>
</div></li>
</ol></section>
<SiteCredit/>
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
.yunquan { --dot: #272632 }
.xiaozhou { --dot: #fa84b4 }
.chudai { --dot: #e2444d }
.juju, .tuzi { --dot: var(--muted) }
.edit-event { color: var(--muted); background: transparent; border: none; padding: 5px }
.edit-event svg { width: 14px; height: 14px }
.event-fields { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 10px }
.event-fields label { min-width: 0 }
.event-link { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; border-top: 1px solid var(--line); padding-top: 12px }
.link-tools { display: flex; justify-content: space-between; align-items: center; gap: 6px }
.link-tools button { flex: none }
.events{scrollbar-width:none;text-align:left}
.events>*{max-width:1080px;margin-inline:auto}
.heading{position:relative}
.heading button{position:absolute;top:50%;translate:0 -50%;border:none;background:transparent;padding:4px}
.add-event{left:0}.bloom{right:0;opacity:.63;transition:.3s}
.bloom img{width:38px;display:block}
.bloom[aria-checked=true]{opacity:1;transform:rotate(-14deg);filter:drop-shadow(0 0 5px white) saturate(2);border-bottom:2px solid var(--accent)}
section{--year-width:145px;--date-width:72px;--axis-width:52px;--axis:calc(var(--year-width) + var(--date-width) + var(--axis-width)/2);position:relative;display:grid;grid-template-columns:var(--year-width) minmax(0,1fr);align-items:start}
section::before{content:'';position:absolute;left:var(--axis);top:0;bottom:0;width:1px;background:#d995a8;pointer-events:none}
section.collapsed::before{background:linear-gradient(#d995a8,#d995a855 18%,#d995a888 50%,#d995a855 82%,#d995a8)}
section.collapsed .year::before{border-color:#deb3c1}
section:last-of-type{margin-bottom:25px}
.year{position:sticky;top:10px;border:none;background:none;display:grid;gap:4px;padding:10px 0;font:500 52px var(--serif);color:#9b4869}
.year small{font:14px var(--hand)}
.year small:after{content:' ＋'}.year[aria-expanded=true] small:after{content:' －'}
ol{min-width:0;list-style:none;padding:0;margin:0}
.folded{mask:linear-gradient(transparent,#0009 43%,#0009 54%,transparent)}
li{display:grid;grid-template-columns:var(--date-width) var(--axis-width) minmax(0,1fr);align-items:center;opacity:0;transition:.45s;transform:translateY(9px)}
li.in{opacity:1;transform:none}
time{font:500 22px var(--serif);text-align:center;color:#91526a}
.bud{align-self:stretch;position:relative;display:grid;place-items:center}
.bud img{width:33px;filter:drop-shadow(0 0 4px white)}
.minor .bud:after{content:'';width:7px;height:7px;background:#c26886;rotate:45deg;box-shadow:0 0 0 4px #fde4ef}
.ticket{position:relative;display:grid;grid-template-columns:minmax(0,1fr) minmax(275px,38%);align-items:center;padding:16px 30px;min-height:106px;gap:12px;overflow-wrap:anywhere}
.minor .ticket{border-bottom:1px dashed #d490a673}
.major .ticket{margin:8px 0;background:linear-gradient(104deg,#fffdf8,#fff4ee);mask:radial-gradient(circle at 0 50%,transparent 10px,#000 11px) left/51% 100% no-repeat,radial-gradient(circle at 100% 50%,transparent 10px,#000 11px) right/51% 100% no-repeat;min-height:138px}
.major .extra{border-left:1px dashed #dba1ae;padding-left:16px;align-self:stretch}
.stamp{position:absolute;right:39%;top:5px;font:27px Pen;rotate:-10deg;color:#ad486966;pointer-events:none}
h2{font:600 21px/1.5 'Noto Serif SC'}
.major h2{font-size:24px;color:#a03960}
h2+p{font:15px/1.6 var(--hand);color:#93536a;margin-top:4px}
.extra{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:7px}
.cast,.links{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:5px}
.cast{gap:5px 8px}
.cast>*{display:inline-flex;align-items:center;gap:4px;white-space:nowrap;font:14px/1.6 var(--hand);color:#64394c}
.cast i{width:13px;height:12px;display:inline-block;background:var(--dot);-webkit-mask:var(--heart);mask:var(--heart)}
@media (hover:hover){.cast a:hover{color:#a03960;text-decoration:underline}}
.cast a[data-pressed]{color:#a03960;text-decoration:underline}
.links:empty,.cast:empty,.extra:has(.links:empty):has(.cast:empty){display:none}
.ticket:not(:has(.cast>* , .links>*)){grid-template-columns:1fr}
.links a{min-width:30px;min-height:30px;justify-content:center}
@media (hover:hover){.links a:hover{background:#f9dbe5;border-radius:50%}}
.links a[data-pressed]{background:#f9dbe5;border-radius:50%}
.links a{font:13px var(--hand);display:inline-flex;gap:4px;align-items:center;padding:3px;color:#90445a}
@media (hover:hover){.links a:hover{text-decoration:underline}}
.links a[data-pressed]{text-decoration:underline}
.links svg{width:16px;height:16px}
.edit-event{position:absolute;right:4px;top:4px}
.events .site-credit{display:flex}
@media(max-width:900px){
section{--year-width:0px;--date-width:45px;--axis-width:26px;grid-template-columns:1fr}
.year::before{content:"";position:absolute;left:var(--axis);width:10px;height:10px;top:50%;translate:-50% -50%;border-radius:50%;border:2px solid #b96685;background:#fff6f5;box-shadow:0 0 0 4px #fde4ef}
.year{position:relative;top:auto;display:flex;justify-content:start;font-size:34px;gap:12px;align-items:baseline;padding:15px 0 10px calc(var(--axis) + 28px)}

time{font-size:16px}.bud img{width:24px}
.ticket,.major .ticket{grid-template-columns:1fr;gap:5px;padding:14px 14px 14px 18px;min-height:100px}
h2,.major h2{font-size:16px;padding-right:9px}
h2+p{font-size:13px}
.extra,.major .extra{flex-flow:row wrap;justify-content:flex-start;border:0;padding:0;gap:1px 10px}
.cast{gap:3px 9px;justify-content:start}.cast>*{font-size:13px}.cast i{width:11px;height:10px}
.links a{font-size:12px;padding:1px}.links svg{width:17px;height:17px}
.stamp{display:none}
}
@media(prefers-reduced-motion:reduce){li{transition:none;transform:none;opacity:1}}
</style>
