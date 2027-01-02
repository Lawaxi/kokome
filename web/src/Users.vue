<script setup>
import { ref, onMounted } from 'vue'
import { Plus, PenLine, UserRound } from 'lucide-vue-next'
import { api, owner, state } from './base'
const rows = ref([]),
  editing = ref(null),
  extra = ref(''),
  busy = ref(false)
async function load() {
  if (owner.value) rows.value = (await api('/users')).items
}
onMounted(load)
function open(row) {
  editing.value = {
    username: '',
    email: '',
    nickname: '',
    avatar: '',
    role: 'user',
    enabled: true,
    ...row,
    password: '',
  }
  extra.value = JSON.stringify(row?.extra || {}, null, 2)
}
async function save() {
  const v = editing.value
  try {
    v.extra = JSON.parse(extra.value)
  } catch {
    throw Error('JSON 格式错误')
  }
  busy.value = true
  try {
    await api('/users', v)
    editing.value = null
    await load()
    Object.assign(state, await api('/session'))
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section v-if="owner" class="users scroll">
    <header>
      <h2>用户管理</h2>
      <button class="primary" @click="open()"><Plus />新增用户</button>
    </header>
    <div v-for="r in rows" :key="r.id" class="userrow" :class="{ off: !r.enabled }">
      <img :src="r.avatar" v-if="r.avatar" alt="" /><UserRound v-else />
      <div><b>{{ r.nickname }}</b> · {{ r.username }}<p>{{ r.email }}</p></div>
      <em>{{ r.enabled ? r.role : '已停用' }}</em>
      <button class="icon" :aria-label="'编辑 ' + r.nickname" @click="open(r)"><PenLine /></button>
    </div>
    <Modal v-if="editing" :title="editing.id ? '编辑用户' : '新增用户'" @close="editing = null">
      <form @submit.prevent="save">
        <div class="cols">
          <label>用户名<input v-model="editing.username" required /></label
          ><label>昵称<input v-model="editing.nickname" placeholder="默认使用用户名" /></label>
        </div>
        <label>邮箱<input type="email" v-model="editing.email" placeholder="选填" /></label
        ><label
          >{{ editing.id ? '新密码' : '密码'
          }}<input
            type="password"
            minlength="10"
            v-model="editing.password"
            autocomplete="new-password"
            :required="!editing.id"
        /></label>
        <label>头像 URL<input type="url" v-model="editing.avatar" /></label>
        <div class="cols">
          <label
            >权限<select v-model="editing.role">
              <option>owner</option>
              <option>admin</option>
              <option>user</option>
            </select></label
          ><label
            >状态<select v-model="editing.enabled">
              <option :value="true">启用</option>
              <option :value="false">停用</option>
            </select></label
          >
        </div>
        <label>其他信息 · JSON<textarea v-model="extra" /></label
        ><button class="primary" :disabled="busy">保存</button>
      </form></Modal
    >
    <SiteCredit />
  </section>
</template>
