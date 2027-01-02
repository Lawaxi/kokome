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
  return days + ' 天 \(' + (n >= 12 ? Math.floor(n / 12) + ' 年 ' : '') + (n % 12) + ' 月\)'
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
      <div class="member-art">
        <Portrait :m="m" />
        <svg class="pearl" viewBox="0 0 500 100" aria-hidden="true">
          <defs>
            <linearGradient id="pearl-line">
              <stop stop-color="white" stop-opacity="0" />
              <stop offset=".34" stop-color="white" />
              <stop offset=".82" stop-color="white" stop-opacity=".85" />
              <stop offset="1" stop-color="white" stop-opacity="0" />
            </linearGradient>
          </defs>
          <path d="M0 4 Q226 148 500 43" fill="none" stroke="url(#pearl-line)" stroke-width="1.5"/>
          <path fill="white" d="M289 66 Q290 78 298 79 Q290 80 289 92 Q288 80 280 79 Q288 78 289 66"/>
        </svg>
        <span class="autograph" role="img" :aria-label="m.name + '的签名'"
          :style="{ '--signature': 'url(/signatures/' + m.id + '.webp)' }" />
      </div>
    </aside>
    <article>
      <header class="who">
        <i class="heart" />
        <h1>{{ m.name }}<span v-if="m.en" class="english-name" lang="en">{{ m.en }}</span></h1>
        <small>{{ m.guest ? '飞行成员' : '见习魔女kokome' }}</small>
      </header>
      <p v-if="m.catchphrase" class="say">“{{ m.catchphrase }}”</p>
      <dl v-if="facts.length">
        <div v-for="[k, v] in facts" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></div>
      </dl>
      <p v-if="m.intro" class="intro">{{ m.intro }}</p>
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
      <footer class="accounts"><Social :key="m.id" :links="m.links" named /></footer>
    </article>
    <SiteCredit />
  </div>
</template>
<style scoped>
.file aside {
  background:none;
  container-type:size;
  width:100%;
  display:grid;
  place-items:center;
  isolation:isolate;
}
.member-art {
  --tint:var(--dot);
  --ink:#467fa1;
  --size:32%;
  --tilt:-5deg;
  --right:4%;
  --bottom:9%;
  position:relative;
  width:min(100cqw,100cqh);
  height:min(100cqh,138cqw);
  isolation:isolate;
}
.member-art::before,.member-art::after {
  content:"";
  position:absolute;
  inset:0;
  pointer-events:none;
}
.member-art::before {
  background:
    radial-gradient(ellipse 33% 37% at 48% 31%,#fffaf2 5%,transparent 100%),
    radial-gradient(ellipse 50% 49% at 47% 47%,color-mix(in srgb,var(--tint) 55%,#fff7ec) 8%,color-mix(in srgb,var(--tint) 32%,transparent) 62%,transparent 100%);
}
.file aside .member-art :deep(.portrait){
  position:relative;
  width:96%;
  mask:linear-gradient(#000 58%,#000e 67%,#0005 79%,transparent 90%),
       radial-gradient(ellipse 51% 35% at 84% 85%,transparent 29%,#000 84%);
  mask-composite:intersect;
}
.member-art::after {
  background:radial-gradient(ellipse 25% 18% at 76% 81%,#fff8f1ae,transparent);
  z-index:1;
}
.autograph,.pearl{position:absolute;pointer-events:none;z-index:2}
.pearl{width:100%;height:auto;left:0;bottom:2%}
.autograph{
  right:var(--right);
  bottom:var(--bottom);
  width:var(--size);
  aspect-ratio:1.5;
  rotate:var(--tilt);
  background:var(--ink);
  mask:var(--signature) center/contain no-repeat;
}
.qianqian .member-art{height:min(100cqh,105cqw);--bottom:10%}
.moli .member-art{--ink:#bc853f;--size:33%;--tilt:3deg;--right:6%;--bottom:8%}
.moli .autograph{aspect-ratio:1}
.ahua .member-art{--tint:color-mix(in srgb,var(--dot) 54%,#b7da66);--ink:#689d6b;--size:29%;--tilt:-5deg;--right:6%}
.dengdeng .member-art{height:min(100cqh,114cqw);--ink:#c2586c;--size:38%;--right:1%;--tilt:-4deg}
.xueji .member-art{height:min(100cqh,117cqw);--ink:#647db1;--size:31%;--tilt:-5deg;--right:5%}
@media(min-width:761px){.file aside{height:calc(100dvh - var(--nav) - 2 * var(--gap) - 12px)}}
@media(max-width:760px){.page.file{gap:14px}}
</style>
