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
import { fail } from './base'
import '@fontsource/cormorant-garamond/500.css'
import '@fontsource/noto-serif-sc/300.css'
import '@fontsource/noto-serif-sc/600.css'
import 'lxgw-wenkai-webfont/lxgwwenkai-regular.css'
import './style.css'
import './fx'
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Members },
    { path: '/member/:id', component: Member },
    { path: '/songs', component: Songs },
    { path: '/events', component: Events },
    { path: '/replays', component: Home },
    { path: '/watch/:bv', component: Watch },
    { path: '/users', component: Users },
  ],
})
let done
router.beforeResolve((to, from) => {
  if (!document.startViewTransition || !from.matched.length || to.path === from.path) return
  return new Promise((go) => {
    document.startViewTransition(() => new Promise((r) => { done = r; go(); setTimeout(r, 600) }))
  })
})
router.afterEach(() => requestAnimationFrame(() => done?.()))
const app = createApp(App)
app.config.errorHandler = fail
app.component('SiteCredit', SiteCredit).component('Modal', Modal).use(router).mount('#app')
