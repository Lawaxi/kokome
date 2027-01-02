<script setup>
import { ref, onMounted, watch, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { KeyRound, UserRound, X, LogOut } from 'lucide-vue-next'
import { state as s, api, owner, editor, fail } from './base'
const router = useRouter(),
  login = ref(false),
  name = ref(''),
  pw = ref(''),
  busy = ref(false),
  err = ref(''),
  menu = ref(false)
const passwordForm = ref(null)
async function changePassword() {
  const { current, password, repeat } = passwordForm.value
  if (password !== repeat) {
    err.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  err.value = ''
  try {
    await api('/password', { current, password })
    passwordForm.value = null
    window.alert('密码已修改')
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = false
  }
}
watch(() => router.currentRoute.value.path, () => { menu.value = false })
async function auth(out = false) {
  busy.value = true
  err.value = ''
  try {
    Object.assign(
      s,
      await api(out ? '/logout' : '/login', out ? {} : { username: name.value, password: pw.value }),
    )
    pw.value = ''
    login.value = false
    menu.value = false
    if (out) router.replace('/')
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  const welcome = document.getElementById('welcome')
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 20000)
  try {
    const [session] = await Promise.all([
      api('/session', undefined, { signal: controller.signal }),
      router.isReady(),
    ])
    Object.assign(s, session, { ready: true })
    await nextTick()
    if (welcome) {
      welcome.classList.add('leaving')
      setTimeout(() => welcome.remove(), 350)
    }
  } catch (e) {
    if (!welcome) return fail(e)
    welcome.querySelector('small').textContent = e.name === 'AbortError' ? '连接超时' : '加载失败'
    welcome.querySelector('a').hidden = false
  } finally {
    clearTimeout(timer)
  }
})
watch(
  () => s.error,
  (v) => {
    if (v) {
      const d = document.querySelector('dialog[open]')
      if (d) {
        d.querySelector('.modal-error')?.remove()
        let a = document.createElement('div')
        a.className = 'modal-error'
        a.textContent = v
        d.firstChild.prepend(a)
        d.scrollTop = 0
        s.error = ''
      }
    }
  },
)
</script>
<template>
  <nav>
    <div class="navinner">
      <router-link class="logo" to="/"><img src="/butterfly.png" alt="见习魔女KOKOME" /></router-link>
      <div class="navlinks">
        <router-link to="/" :class="{ on: $route.path == '/' || $route.path.startsWith('/member') }">成员</router-link>
        <router-link to="/songs" active-class="on">原创曲</router-link>
        <router-link to="/events" active-class="on">活动</router-link>
        <router-link to="/replays" :class="{ on: /^\/(replays|watch)/.test($route.path) }">录播库</router-link>
        <router-link v-if="editor" to="/upload" active-class="on">录播上传</router-link>
        <router-link v-if="owner" to="/users" active-class="on">用户管理</router-link>
      </div>
      <button
        class="login"
        v-if="!s.user"
        @click="login = true; err = ''"
        aria-label="登录"
      >
        <UserRound /><span>登录</span>
      </button>
      <div class="account" v-else>
        <button class="login" @click="menu = !menu" aria-label="账户">
          <img v-if="s.user.avatar" :src="s.user.avatar" /><UserRound v-else /><span>{{
            s.user.nickname
          }}</span></button
        ><div class="logout" v-if="menu">
          <button @click="menu = false; err = ''; passwordForm = {current:'',password:'',repeat:''}"><KeyRound />修改密码</button>
          <button @click="auth(true)"><LogOut />退出登录</button>
        </div>
      </div>
    </div>
  </nav>
  <main v-if="s.ready" :class="{ landing: $route.path === '/', discography: ['/songs', '/events'].includes($route.path) }"><router-view :key="$route.path + '-' + (s.user?.id || 0)" /></main>
  <SiteCredit v-if="s.ready && !['/', '/songs', '/events'].includes($route.path)" class="fixed-credit" />
  <aside v-if="s.error" class="error" role="alert" @click="s.error = ''">{{ s.error }} <X /></aside>
  <Modal v-if="login" title="登录" @close="login = false"
    ><form @submit.prevent="auth()">
      <label>用户名<input required autocomplete="username" v-model="name" /></label
      ><label>密码<input required type="password" autocomplete="current-password" v-model="pw" /></label
      ><small v-if="err">{{ err }}</small
      ><button class="primary" :disabled="busy">登录</button>
    </form></Modal
  >
  <Modal v-if="passwordForm" title="修改密码" @close="passwordForm = null">
    <form @submit.prevent="changePassword">
      <label>当前密码<input required type="password" autocomplete="current-password" v-model="passwordForm.current" /></label>
      <label>新密码<input required type="password" autocomplete="new-password" minlength="10" maxlength="256" placeholder="至少 10 位" v-model="passwordForm.password" /></label>
      <label>确认新密码<input required type="password" autocomplete="new-password" v-model="passwordForm.repeat" /></label>
      <small v-if="err">{{ err }}</small>
      <button class="primary" :disabled="busy">保存密码</button>
    </form>
  </Modal>
</template>
<style>
.account .logout{display:grid;width:max-content;padding:6px;border-radius:14px;z-index:5;background:#fff8fb}
.account .logout button{background:transparent;justify-content:flex-start}
.account .logout button:hover{background:#fde3ef}
</style>
