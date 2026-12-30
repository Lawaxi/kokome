import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import Home from './Home.vue'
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
    { path: '/', component: Home },
    { path: '/watch/:bv', component: Watch },
    { path: '/users', component: Users },
  ],
})
const app = createApp(App)
app.config.errorHandler = fail
app.component('Modal', Modal).use(router).mount('#app')
