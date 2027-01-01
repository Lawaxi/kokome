<script setup>
import { ref, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { UserRound, X, LogOut, LoaderCircle } from 'lucide-vue-next'
import { state as s, api, owner, editor, fail } from './base'
const router = useRouter(),
  login = ref(false),
  name = ref(''),
  pw = ref(''),
  busy = ref(false),
  err = ref(''),
  menu = ref(false)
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
  try {
    Object.assign(s, await api('/session'), { ready: true })
  } catch (e) {
    fail(e)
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
      <router-link class="logo" to="/"><img src="/butterfly.png" alt="见习魔女KOKOME" /><span aria-hidden="true">Kokome</span></router-link>
      <div class="navlinks">
        <router-link to="/" :class="{ on: $route.path == '/' || $route.path.startsWith('/member') }">成员</router-link>
        <router-link to="/songs" active-class="on">原创曲</router-link>
        <router-link to="/events" active-class="on">活动</router-link>
        <router-link to="/replays" :class="{ on: /^\/(replays|watch)/.test($route.path) }">录播库</router-link>
        <router-link v-if="editor" class="upload-desktop" to="/upload" active-class="on">录播上传</router-link>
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
        ><button class="logout" v-if="menu" @click="auth(true)"><LogOut />退出登录</button>
      </div>
    </div>
  </nav>
  <main v-if="s.ready" :class="{ discography: ['/songs', '/events'].includes($route.path) }"><router-view :key="$route.path + '-' + (s.user?.id || 0)" /></main>
  <LoaderCircle v-else class="spin" />
  <SiteCredit v-if="s.ready && !['/songs', '/events'].includes($route.path)" class="fixed-credit" />
  <aside v-if="s.error" class="error" role="alert" @click="s.error = ''">{{ s.error }} <X /></aside>
  <Modal v-if="login" title="登录" @close="login = false"
    ><form @submit.prevent="auth()">
      <label>用户名<input required autocomplete="username" v-model="name" /></label
      ><label>密码<input required type="password" autocomplete="current-password" v-model="pw" /></label
      ><small v-if="err">{{ err }}</small
      ><button class="primary" :disabled="busy">登录</button>
    </form></Modal
  >
</template>

<style> @media(max-width: 900px), (hover:none) and (pointer:coarse) { .upload-desktop { display:none!important } } </style>
