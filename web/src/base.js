import { reactive, computed } from 'vue'
export const state = reactive({
  user: null,
  csrf: '',
  members: {},
  categories: [],
  error: '',
  ready: false,
  videos: [],
})
export const owner = computed(() => state.user?.role === 'owner')
export const editor = computed(() => owner.value || state.user?.role === 'admin')
export const publicMembers = ['qianqian', 'moli', 'ahua', 'dengdeng', 'xueji']
export const people = [...publicMembers, 'chenzai', 'camera']
export const person = (k) => state.members[k] || '其他'
export const title = (v) => v?.title || '见习魔女kokome直播回放'
export const total = (v) =>
  v?.parts.every((p) => p.duration_sec) ? v.parts.reduce((a, p) => a + p.duration_sec, 0) : null
export const format = (v, long = Number(v) >= 3600) => {
  let x = Math.max(0, Math.floor(Number(v) || 0))
  let a = [Math.floor(x / 3600), Math.floor(x / 60) % 60, x % 60]
  if (!long && !a[0]) a.shift()
  return a.map((n) => String(n).padStart(2, '0')).join(':')
}
export function fail(e) {
  if (e.name !== 'AbortError') state.error = e.message || String(e)
}
export async function api(path, data, opts = {}) {
  const config = { headers: {}, ...opts }
  if (data !== undefined) {
    config.method = 'POST'
    config.headers['X-CSRF-Token'] = state.csrf
    if (data instanceof FormData) config.body = data
    else {
      config.headers['Content-Type'] = 'application/json'
      config.body = JSON.stringify(data)
    }
  }
  let r = await fetch('/api' + path, config)
  if (!r.ok) {
    let d = await r.json().catch(() => ({}))
    throw new Error(d.error || '请求失败 ' + r.status)
  }
  return opts.blob ? r.blob() : r.json()
}
export async function download(path, body, name) {
  const obj = URL.createObjectURL(await api(path, body, { blob: true }))
  const link = document.createElement('a')
  link.href = obj
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(obj), 30000)
}
export const saveVideos = (ids) => download('/videos/export', { bvids: ids }, 'videos.json')
export async function refresh() {
  state.videos = (await api('/videos')).items
}
export function badges(v) {
  return (v?.categories || []).map((k) => state.categories.find((c) => c.code === k)).filter(Boolean)
}
export function toggle(array, key) {
  return array.includes(key) ? array.filter((k) => k !== key) : [...array, key]
}
