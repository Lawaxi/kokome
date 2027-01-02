<script setup>
import { ref } from 'vue'
import { api, state, people, toggle, person } from './base'
import { Search, Plus } from 'lucide-vue-next'
const props = defineProps({ video: Object })
const emit = defineEmits(['close', 'saved'])
const v = ref(
  props.video
    ? JSON.parse(JSON.stringify(props.video))
    : {
        bvid: '',
        title: '',
        categories: [],
        start_time: null,
        date: null,
        participants: [],
        has_other: null,
        mc_topic: '',
        notes: '',
        special_topics: [],
        parts: [],
      },
)
const topics = ref(v.value.special_topics.join('\n')),
  busy = ref(false)
let resolved = ""
async function lookup() {
  busy.value = true
  try {
    const bvid=v.value.bvid
    const data=await api('/resolve',{bvid})
    if(v.value.bvid!==bvid)return
    Object.assign(v.value,data)
    resolved=bvid
    topics.value = v.value.special_topics.join('\n')
  } finally {
    busy.value = false
  }
}
const syncNotice = ref('')
async function syncRemote() {
  if (busy.value) return
  busy.value = true
  syncNotice.value = ''
  try {
    const d = v.value
    const r = await api('/recording/refresh/' + d.bvid, { revision: d.revision })
    d.parts = r.parts
    d.sync_token = r.sync_token
    if (r.recording) {
      if (confirm('是否同步标题信息？\n' + r.recording.title + '\n' +
        r.recording.date + ' ' + r.recording.start_time + '（北京时间）')) {
        Object.assign(d, r.recording)
      }
    } else {
      if (r.title) d.title = r.title
      if (r.date) d.date = r.date
    }
    if (r.mc_topic) d.mc_topic = r.mc_topic
    if (r.participants.length) d.participants = r.participants
    if (r.special_topics.length) topics.value = r.special_topics.join('\n')
    syncNotice.value = (r.warning || '已同步 B 站信息') + '，保存后生效。'
  } catch (err) {
    syncNotice.value = err.message
  } finally {
    busy.value = false
  }
}
async function save() {
  if (busy.value) return
  if(!props.video && (!v.value.parts.length || (resolved && resolved!==v.value.bvid))) await lookup()
  const d = {
    ...v.value,
    special_topics: topics.value
      .split('\n')
      .map((t) => t.trim())
      .filter(Boolean),
  }
  if (!d.parts.length) throw Error('缺少分 P')
  busy.value = true
  try {
    if (props.video) await api('/videos/' + d.bvid, d)
    else {
      let data = new FormData()
      data.append('files', new Blob([JSON.stringify(d)]), 'video.json')
      const res = await api('/videos/import', data)
      if (!res.saved) throw Error('BV 已存在')
    }
    emit('saved')
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <Modal :title="video ? '视频信息' : '添加录播'" @close="emit('close')"
    ><form @submit.prevent="save">
      <label
        >BV 号
        <div class="flex">
          <input v-model.trim="v.bvid" :readonly="!!video || busy" required pattern="BV[0-9A-Za-z]{10}" /><button
            v-if="!video"
            type="button"
            :disabled="busy"
            @click="lookup"
          >
            <Search />读取
          </button>
        </div></label
      >
      <label>标题<input v-model="v.title" maxlength="250" /></label>
      <div class="cols">
        <label>直播日期<input type="date" v-model="v.date" /></label
        ><label>开播时间<input type="time" step="1" v-model="v.start_time" /></label>
      </div>
      <div>
        类别
        <div class="flex wrap">
          <button
            type="button"
            v-for="c in state.categories"
            :key="c.code"
            :class="{ active: v.categories.includes(c.code) }"
            @click="v.categories = toggle(v.categories, c.code)"
          >
            {{ c.label }}
          </button>
          <button type="button" :class="{ active: !v.categories.length }" @click="v.categories = []">
            其他
          </button>
        </div>
      </div>
      <div>
        参演成员
        <div class="flex wrap">
          <button
            type="button"
            v-for="k in people"
            :key="k"
            :class="['speaker', k, { chosen: v.participants.includes(k) }]"
            :aria-pressed="v.participants.includes(k)"
            @click="v.participants = toggle(v.participants, k)"
          >
            {{ person(k) }}
          </button>
        </div>
      </div>
      <label
        >陌生人<select v-model="v.has_other">
          <option :value="null">未确认</option>
          <option :value="true">有</option>
          <option :value="false">无</option>
        </select></label
      >
      <label>MC 话题<textarea v-model="v.mc_topic" /></label
      ><label>特殊主题<textarea v-model="topics" /></label><label>备注<textarea v-model="v.notes" /></label>
      <div v-for="p in v.parts" :key="p.page" class="partedit">
        <label>P{{ p.page }} 标题<input v-model="p.part_title" /></label
        ><label
          >时长（秒）<input
            type="number"
            min="0"
            step="any"
            :value="p.duration_sec"
            @input="p.duration_sec = $event.target.value ? +$event.target.value : null"
        /></label>
      </div>
      <button
        v-if="!video"
        type="button"
        @click="v.parts.push({ page: v.parts.length + 1, part_title: '' })"
      >
        <Plus />分 P
      </button>
      <small v-if="syncNotice" role="status">{{ syncNotice }}</small>
      <div class="flex">
        <button v-if="video" type="button" :disabled="busy" @click="syncRemote">同步 B 站信息</button>
        <button class="primary" :disabled="busy">保存</button>
      </div>
    </form></Modal
  >
</template>
