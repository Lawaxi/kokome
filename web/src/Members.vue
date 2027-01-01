<script setup>
import { members, groupLinks } from './data'
import Social from './Social.vue'
const stageFolder = '/photos/stage/'
const stars = Array.from({length:96}, (_,i) => ({
  left: (i * 67.531 % 100) + '%', top: (i*i*13.47 % 98) + '%',
  animationDelay: -(i%13)*.45 + 's'
}))
const threads = Array.from({length:36},(_,i) =>
  `M-80 ${45+i*4} C150 ${320-i*5} 250 ${62+i*5} 510 ${212+i*2} S990 ${328-i*3} 1130 ${195-i*2} S1350 ${194+i*5} 1540 ${14+i}`)
</script>
<template>
  <div class="stage-scroll scroll">
    <div class="ensemble">
      <div class="stage">
        <div class="scene">

          <div class="cast">
            <router-link v-for="m in members" :key="m.id" class="look" :class="m.id" :to="'/member/'+m.id"  :aria-label="m.name+(m.guest?' 飞行成员':'')">
              <span class="costume"><img :src="stageFolder+m.id+'.webp'" alt=""/></span>
              <span class="label"><b>{{m.name}}</b><small v-if="m.guest">飞行成员</small></span>
            </router-link>
          </div>
          <svg aria-hidden="true" class="silk" viewBox="0 0 1440 380" preserveAspectRatio="none"><defs><linearGradient id="stage-fade"><stop stop-color="#ead7ff"/><stop offset=".23" stop-color="#c8c4ff"/><stop offset=".45" stop-color="#cc9dff" stop-opacity="0"/><stop offset=".55" stop-color="#cc9dff" stop-opacity="0"/><stop offset=".8" stop-color="#f9d1ec"/><stop offset="1" stop-color="#c2bdff"/></linearGradient></defs><g fill="none" stroke="url(#stage-fade)" ><path v-for="(d,i) in threads" :key="i" :d="d" :opacity="i ? .11 : .8"/></g></svg>

          <div class="dust" aria-hidden="true"><i v-for="(style,i) in stars" :key="i" :style="style" :class="{star:i%11===0}"/></div>
          <h1 class="wordmark" aria-label="见习魔女 KOKOME">
            <svg viewBox="0 0 516 182" aria-hidden="true">
              <defs>
                <linearGradient id="moonSilver" x1="0" y1="0" x2=".24" y2="1">
                  <stop stop-color="#c0c4f9"/><stop offset=".28" stop-color="#fffaff"/>
                  <stop offset=".48" stop-color="#eee9ff"/><stop offset=".68" stop-color="#bfb9eb"/>
                  <stop offset=".85" stop-color="#fff7ee"/><stop offset="1" stop-color="#c6c4f5"/>
                </linearGradient>
                <path id="letterK" d="M0 0H28L20 6V44L59 5L53 0H81L68 6L38 36L70 80L80 87H49L55 81L29 45L20 54V81L28 87H0L7 81V6Z"/>
                <path id="letterO" fill-rule="evenodd" d="M0 17L34 -3L71 15V69L38 90L0 71ZM13 18V65L42 80L58 69V21L29 6Z"/>
                <path id="shine" d="M0 -18Q1 -1 12 0Q1 1 0 18Q-1 1 -12 0Q-1 -1 0 -18" fill="#fff"/>
              </defs>
              <text x="262" y="60" fill="url(#moonSilver)" text-anchor="middle">见习魔女</text>
              <image href="/butterfly.png" x="347" y="0" width="48" height="48" transform="rotate(17 371 24)"/>
              <g fill="url(#moonSilver)" stroke="#fff8ff" stroke-width=".85" stroke-linejoin="round" transform="translate(9 84)">
                <use href="#letterK"/><use href="#letterO" x="83"/>
                <use href="#letterK" x="162"/><use href="#letterO" x="245"/>
                <path d="M324 0H345L375 54L403 0H424L417 6V81L424 87H397L404 81V14L372 75L337 15V81L345 87H324L331 81V6Z"/>
                <path d="M433 0H493L494 16L486 6H453V39H479L485 32V52L479 45H453V81H488L498 69L496 87H433L440 81V6Z"/>
              </g>
              <use href="#shine" x="466" y="82"/><use href="#shine" transform="translate(498 59) scale(.48)"/>
            </svg>
          </h1>
        </div>
      </div>
      <div class="ensemble-foot">
        <img src="/photos/home/office.png" alt="栗原次元office"/>
        <span>初披露　<time>2024.11.02</time></span>
        <Social :links="groupLinks"/>
      </div>
      <SiteCredit/>
    </div>
  </div>
</template>
<style scoped>
.stage{position:relative;overflow:hidden;isolation:isolate;}.stage:before{content:'';position:absolute;inset:0;background:repeating-conic-gradient(from 158deg at 50% -38%,transparent 0deg,#d9ccff10 3deg,transparent 7deg,transparent 12deg);filter:blur(13px);mask-image:linear-gradient(transparent,black 32%,transparent 88%)}
 .scene{margin:auto;position:relative}
.cast{position:absolute;inset:0;mix-blend-mode:screen}
.look{position:absolute;top:var(--y);left:var(--x);width:17%;height:66%;transform:translateX(-50%);mix-blend-mode:screen}
.costume{position:absolute;top:0;left:50%;width:var(--w);transform:translateX(-50%);filter:contrast(1.24) brightness(.84);pointer-events:none;mask-image:linear-gradient(black 54%,transparent 95%);transition:translate .48s,filter .48s}
.look:is(:hover,:focus-visible) .costume{translate:0 -2%;filter:contrast(1.23) brightness(1)}
.look img{width:100%;display:block;clip-path:polygon(30% 0,64% 0,65% 17%,76% 21%,100% 24%,100% 95%,0 95%,0 25%,33% 22%)}
.look:nth-child(2) img,.look:nth-child(4) img{clip-path:polygon(37% 0,73% 0,100% 16%,100% 95%,0 95%,0 26%,41% 23%)}
.silk{position:absolute;left:0;width:100%;bottom:0;height:60%;pointer-events:none;animation:float 8s ease-in-out infinite alternate}.dust{position:absolute;inset:0;pointer-events:none}.dust i{position:absolute;background:#fff;border-radius:100%;box-shadow:0 0 6px 0px #e0b3ff;animation:shine 4s infinite alternate}.dust .star{clip-path:polygon(50% 0,58% 41%,95% 50%,58% 58%,50% 100%,42% 59%,5% 50%,42% 41%)}@keyframes shine{from{opacity:.17}to{opacity:.94}}@keyframes float{to{transform:translateY(3%) scaleX(1.03)}}

.stage-scroll{height:100%;overflow-x:hidden;scrollbar-width:none}
.ensemble{min-height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center}
.stage{width:100%;background:radial-gradient(ellipse closest-side at center,#78538c,#382850 61%,transparent 105%),var(--bg)}

.dust i{width:2px;height:2px}.dust .star{width:14px;height:14px}
.scene{width:min(100%,1500px,calc((100dvh - 200px)*2.06));min-width:min(100%,680px);aspect-ratio:2.06;container-type:inline-size}
.look{--w:122%;--y:15%}
.qianqian{--x:16%}.moli{--x:33%;--y:7%;--w:131%}.ahua{--x:50%;--y:0%;--w:144%}.dengdeng{--x:67%;--y:6%;--w:131%}.xueji{--x:84%;--y:12%;--w:139%}
.label{position:absolute;display:flex;align-items:center;flex-direction:column;left:50%;top:78%;transform:translateX(-50%);white-space:nowrap;text-shadow:0 1px 6px #000;line-height:1}
.label b{font:500 clamp(16px,1.85cqw,29px) var(--serif);letter-spacing:.18em}
.label small{font:11px/1.5 sans-serif;letter-spacing:.13em;color:#eae2ff;margin-top:5px}
.label:before{content:"";width:7px;height:7px;rotate:45deg;background:var(--dot);box-shadow:0 0 10px var(--dot);margin-bottom:10px}
.look:is(:hover,:focus-visible) .label b{color:var(--dot)}
.cast{top:20%}
.look{--y:4%}
.label{top:102%}
.costume{mask-image:linear-gradient(black 52%,transparent 78%)}
.wordmark{position:absolute;left:50%;top:-1%;width:26%;transform:translateX(-50%);margin:0;pointer-events:none;filter:drop-shadow(0 2px 5px #150c34)}
.wordmark svg{display:block;width:100%;height:auto;overflow:visible}
.wordmark text{font:600 54px 'Noto Serif SC',serif;letter-spacing:9px}
.ensemble-foot{display:flex;align-items:center;justify-content:center;gap:26px;color:var(--muted);font-size:12px;letter-spacing:.1em;margin:24px 0 40px;position:relative}
.ensemble-foot img{width:96px;filter:brightness(0) invert(.9)}
.ensemble-foot :deep(.pop){top:auto;bottom:32px}


.ensemble-foot{margin:26px 0 12px}
@media(max-width:760px){
.scene{width:100%;aspect-ratio:1.10}
.cast{top:12%;height:56%}
.look{width:19%}
.qianqian{--x:12%}.moli{--x:31%}.dengdeng{--x:69%}.xueji{--x:88%}
.label b{font-size:15px}
.label small{font-size:10px;letter-spacing:0}
.label:before{width:5px;height:5px;margin-bottom:6px}
.wordmark{width:53%;top:1%}
.cast{top:31%}
.label{top:91%}
.dust i:nth-child(even){display:none}.dust{opacity:.65}
.ensemble-foot{flex-wrap:wrap;gap:18px;margin:28px 0 0}.ensemble-foot .social{width:100%;justify-content:center}
.ensemble{padding-top:5dvh;justify-content:space-evenly}
}
@media(prefers-reduced-motion:reduce){.silk,.dust i{animation:none}.costume{transition:none}}
</style>