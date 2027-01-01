const calm = matchMedia('(prefers-reduced-motion: reduce)')
addEventListener('click', (e) => {
  const b = e.target.closest?.('button.speaker, .more, .hits header button')
  if (!b || calm.matches) return
  const color = getComputedStyle(b).getPropertyValue('--dot') || '#ff8cc6'
  const r = b.getBoundingClientRect()
  for (let i = 0; i < 12; i++) {
    const h = document.createElement('span')
    h.className = 'burst'
    h.style.cssText = `left:${r.left + r.width / 2}px;top:${r.top + r.height / 2}px;background:${color}`
    document.body.append(h)
    const a = (i / 12) * Math.PI * 2, d = 40 + Math.random() * 45
    h.animate(
      [
        { transform: 'translate(-50%,-50%) scale(.3)', opacity: 1 },
        { transform: `translate(${Math.cos(a) * d}px,${Math.sin(a) * d}px) scale(1.1) rotate(${Math.random() * 90 - 45}deg)`, opacity: 0 },
      ],
      { duration: 700, easing: 'cubic-bezier(.2,.7,.3,1)' },
    ).onfinish = () => h.remove()
  }
})

let press
function clearPress() {
  if (!press) return
  clearTimeout(press.timer)
  for (const el of press.nodes) el.removeAttribute('data-pressed')
  press = null
}
function releaseAfter(ms) {
  if (!press) return
  clearTimeout(press.timer)
  press.timer = setTimeout(clearPress, ms)
}
const passiveCapture = { capture: true, passive: true }
document.addEventListener('pointerdown', e => {
  clearPress()
  document.documentElement.classList.toggle('touch-ui', e.pointerType !== 'mouse')
  if (e.pointerType === 'mouse' || !e.isPrimary || e.button !== 0) return
  const el = e.target.closest('a[href],button,.btn,summary,[role="button"],.names.selectable')
  if (!el || el.matches(':disabled,[aria-disabled="true"]')) return
  const nodes = el.closest('.ensemble')
    ? Array.from(el.closest('.ensemble').querySelectorAll('a')).filter(a => a.getAttribute('href') === el.getAttribute('href'))
    : [el]
  const row = el.closest('.vrow,.line')
  if (row) nodes.push(row)
  press = { id: e.pointerId, x: e.clientX, y: e.clientY, nodes }
  for (const node of nodes) node.setAttribute('data-pressed', '')
}, passiveCapture)
document.addEventListener('pointermove', e => {
  if (e.pointerType === 'mouse') document.documentElement.classList.remove('touch-ui')
  if (press?.id === e.pointerId && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10) clearPress()
}, passiveCapture)
document.addEventListener('pointerup', e => {
  if (press?.id === e.pointerId) releaseAfter(240)
}, passiveCapture)
for (const event of ['pointercancel','contextmenu','visibilitychange','keydown']) {
  document.addEventListener(event, clearPress, passiveCapture)
}
window.addEventListener('pagehide', clearPress)
window.addEventListener('blur', clearPress)
export function bindPress(router) {
  router.beforeEach(() => releaseAfter(8000))
  router.afterEach(() => releaseAfter(140))
  router.onError(clearPress)
}
