import SiteCredit from './SiteCredit.vue'
import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import Home from './Home.vue'
import Members from './Members.vue'
import Member from './Member.vue'
import Songs from './Songs.vue'
import Events from './Events.vue'
import './pages.css'
import Watch from './Watch.vue'
import Users from './Users.vue'
import Modal from './Modal.vue'
import { members } from './data'
import { setPageTitle } from './pageTitle'
import { fail } from './base'
import '@fontsource/cormorant-garamond/500.css'
import '@fontsource/noto-serif-sc/300.css'
import '@fontsource/noto-serif-sc/600.css'
import 'lxgw-wenkai-webfont/lxgwwenkai-regular.css'
import './style.css'
import '@fontsource/cormorant-garamond/500-italic.css'
import './night.css'
import './fx'
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/upload', component: () => import('./Recording.vue'), meta: { title: '录播上传' } },
    { path: '/', component: Members },
    { path: '/member/:id', component: Member },
    { path: '/songs', component: Songs, meta: { title: '原创曲' } },
    { path: '/events', component: Events, meta: { title: '活动' } },
    { path: '/replays', component: Home, meta: { title: '录播库' } },
    { path: '/watch/:bv', component: Watch, meta: { title: '录播库' } },
    { path: '/users', component: Users, meta: { title: '用户管理' } },
  ],
})
let done
router.beforeResolve((to, from) => {
  if (!document.startViewTransition || !from.matched.length || to.path === from.path) return
  return new Promise((go) => {
    const transition = document.startViewTransition(() => new Promise((r) => { done = r; go(); setTimeout(r, 600) }))
    transition.ready.catch(e => { if (e.name !== "AbortError") console.warn(e) })
  })
})
router.afterEach((to, from, failure) => {
  requestAnimationFrame(() => done?.())
  if (failure || (to.path === from.path && from.matched.length)) return
  if (to.params.id) {
    const member = members.find(m => m.id === to.params.id) || members[0]
    setPageTitle(member?.name || '成员')
  } else setPageTitle(to.meta.title)
})
const app = createApp(App)
app.config.errorHandler = fail
app.component('SiteCredit', SiteCredit).component('Modal', Modal).use(router).mount('#app')
