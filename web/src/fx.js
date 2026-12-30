// 点爱心时炸开一小簇同色爱心;台词卡片跟随指针微微倾斜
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
