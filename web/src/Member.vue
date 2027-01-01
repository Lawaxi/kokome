<script setup>
import { computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft } from 'lucide-vue-next'
import { members } from './data'
import Portrait from './Portrait.vue'
import Social from './Social.vue'
const route = useRoute()
const io = new IntersectionObserver((es) => es.forEach((e) => e.target.classList.toggle('in', e.isIntersecting)), { threshold: 0.15 })
onMounted(() => document.querySelectorAll('.file dl>div, .album li').forEach((el) => io.observe(el)))
onUnmounted(() => io.disconnect())
const m = computed(() => members.find((x) => x.id === route.params.id) || members[0])
const debut = computed(() => {
  const match = m.value.joined?.trim().match(/^(\d{4})[.\/-](\d{1,2})[.\/-](\d{1,2})$/)
  if (!match) return null
  const [, year, month, day] = match
  const date = new Date(+year, +month - 1, +day)
  if (date.getMonth() !== +month - 1 || date.getDate() !== +day) return null
  return { date, label: [year, month.padStart(2, '0'), day.padStart(2, '0')].join('.') }
})
const tenure = computed(() => {
  if (!debut.value) return ''
  const a = debut.value.date, b = new Date()
  let n = (b.getFullYear() - a.getFullYear()) * 12 + b.getMonth() - a.getMonth()
  if (b.getDate() < a.getDate()) n--
  const days = Math.floor((b - a) / 864e5)
  if (days < 0) return ''
  return days + ' 天 \(' + (n >= 12 ? Math.floor(n / 12) + ' 年 ' : '') + (n % 12) + ' 个月\)'
})
const star = computed(() => {
  const [mo, day] = m.value.birthday.split('.').slice(-2).map(Number)
  if (!mo) return ''
  const names = '摩羯 水瓶 双鱼 白羊 金牛 双子 巨蟹 狮子 处女 天秤 天蝎 射手 摩羯'.split(' ')
  const edge = [20, 19, 21, 20, 21, 22, 23, 23, 23, 24, 23, 22]
  return names[day < edge[mo - 1] ? mo - 1 : mo] + '座'
})
const facts = computed(() => [
  ['生日', m.value.birthday], ['星座', star.value],
  ['应援色', m.value.color], ['身高', m.value.height],['MBTI', m.value.mbti],
  ['出道日期', m.value.joined], ['出道时长', tenure.value],
  ['身份', m.value.persona],['本体', m.value.origin], 
  ['喜欢', m.value.likes], ['擅长', m.value.skill],
].filter(([, value]) => value))
const shots = computed(() => m.value.gongshi.filter(p => p.src))
</script>
<template>
  <div :class="['page', 'scroll', 'file', m.id]">
    <aside>
      <router-link to="/" class="icon" aria-label="返回全员"><ArrowLeft /></router-link>
      <Portrait :m="m" :src="'/photos/home/'+m.id+'.webp'" />
    </aside>
    <article>
      <div class="member-index">
        <router-link v-for="x in members" :key="x.id" :to="'/member/'+x.id" :class="x.id">{{ x.name }}</router-link>
      </div>
      <header class="who">
        <i class="heart" />
        <h1>{{ m.name }}<span v-if="m.en" class="english-name" lang="en">{{ m.en }}</span></h1>
        <small>{{ m.guest ? '飞行成员' : '见习魔女kokome' }}</small>
      </header>
      <p v-if="m.catchpharse" class="say">“{{ m.catchpharse }}”</p>
      <router-link class="voices" :to="{path:'/replays',query:{who:m.id}}">{{ m.name }}的录播台词　↗</router-link>
      <dl v-if="facts.length">
        <div v-for="[k, v] in facts" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></div>
      </dl>
      <p v-if="m.intro" class="intro">{{ m.intro }}</p>
      <footer class="accounts"><Social :key="m.id" :links="m.links" named /></footer>
      <h2 v-if="shots.length"><span>公式照记录</span></h2>
      <ol v-if="shots.length" class="album">
        <li v-for="(p, i) in shots" :key="i">
          <time v-if="p.date">{{ p.date }}</time>
          <figure>
            <img :src="p.src" :alt="p.title" loading="lazy" />
            <figcaption>{{ p.title || '公式照' }}</figcaption>
          </figure>
        </li>
      </ol>
      
    </article>
    <SiteCredit />
  </div>
</template>
