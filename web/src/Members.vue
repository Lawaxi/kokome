<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { members, groupLinks } from './data'
import Social from './Social.vue'
import Portrait from './Portrait.vue'
const hall = ref()
let frame = 0, io
function move() {
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(() => {
    const box = hall.value.getBoundingClientRect()
    for (const el of hall.value.querySelectorAll(".one")) {
      const p = (el.getBoundingClientRect().top - box.top) / box.height
      el.style.setProperty('--p', Math.max(-1, Math.min(1, p)).toFixed(3))
    }
  })
}
onMounted(() => {
  io = new IntersectionObserver((es) => es.forEach((e) => e.target.classList.toggle('in', e.isIntersecting)), { threshold: 0.35 })
  for (const el of hall.value.querySelectorAll(".one")) io.observe(el)
  if (matchMedia('(max-width:760px),(max-aspect-ratio:1/1)').matches) move()
})
onUnmounted(() => { io.disconnect(); cancelAnimationFrame(frame) })
const narrow = () => matchMedia('(max-width:760px),(max-aspect-ratio:1/1)').matches && move()
</script>
<template>
  <div class="page home5">
    <img class="office-logo" src="/photos/home/office.png" alt="栗原次元office" width="952" height="294" />
    <h1>见习魔女KOKOME</h1>
    <p class="debut">初披露 <time datetime="2024-11-02">2024.11.2</time></p>
    <Social class="rail" :links="groupLinks" />
    <div class="five" ref="hall" @scroll.passive="narrow">
      <router-link v-for="(m, i) in members" :key="m.id" :to="'/member/' + m.id" :class="['one', m.id]" :style="{ '--i': i }">
        <Portrait :m="m" :src="'/photos/home/' + m.id + '.webp'" />
        <span class="tag"><i class="heart" /><b>{{ m.name }}</b><small v-if="m.guest">飞行成员</small></span>
        <span class="no">0{{ i + 1 }} / 05</span>
      </router-link>
      <SiteCredit />
    </div>
  </div>
</template>
