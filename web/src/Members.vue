<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { members, groupLinks } from './data'
import Social from './Social.vue'
const paths=[
'M0 525 L64 490 Q87 438 125 414 Q142 409 150 432 L180 407 Q210 390 197 438 L241 402 L253 404 Q260 267 328 247 L395 227 L460 179 Q574 204 632 343 Q646 386 584 431 Q606 490 555 512 L569 526 Q596 503 607 560 Q637 531 648 582 Q698 622 678 680 L697 755 Q722 766 697 790 L755 1003 L755 1200 H0 V1021 L118 978 L115 930 L0 963Z',
'M1029 350 Q1060 330 1034 242 L1025 107 Q1029 47 1090 31 L1161 11 L1248 21 L1299 7 L1290 45 L1335 95 L1313 107 L1378 210 L1361 347 Q1449 384 1410 463 L1362 544 Q1362 613 1326 637 Q1321 700 1324 733 L1321 770 L1369 899 L1430 1070 L1270 1200 H785 L742 1150 L674 1134 L686 1098 L630 1074 L662 1024 L777 880 L824 834 L899 775 L938 670 L906 548 L886 417 L948 350Z',
'M304 853 Q311 786 357 710 Q343 673 306 706 L166 873 L179 885 L163 913 L174 940 L157 932 L142 914 L151 945 L130 940 L98 964 L77 1028 L60 1066 L45 1025 L18 1069 L0 1053 L0 935 L80 867 L77 847 L264 594 Q287 572 280 511 L302 474 L283 449 L284 410 L339 358 L345 311 L331 283 L351 161 Q343 86 429 57 Q534 13 621 149 L620 275 L628 308 L616 358 L676 315 L801 130 L799 117 L865 47 L879 7 L879 0 H990 L877 171 L866 174 L725 394 L704 458 L711 509 L743 560 L735 623 L769 703 L769 740 Q926 880 1036 1136 L970 1138 L844 1200 H392 L186 1142 L158 1046 L269 905Z',
'M174 1200 L20 1067 L98 932 L98 905 L164 871 L163 827 Q80 807 87 596 L78 434 L45 298 L60 212 L91 202 L131 186 L175 155 L250 149 Q283 105 291 166 L305 198 L288 210 L317 323 L319 376 L407 381 L452 345 L496 343 L732 170 L748 127 L767 121 L791 76 Q806 4 821 35 L815 102 L845 98 L946 66 L939 83 L880 118 L973 119 L964 132 L884 148 L960 159 L947 171 L897 177 L909 221 L845 197 L793 194 L744 229 L549 407 L558 460 L523 487 L532 598 L529 702 L548 728 L651 753 L654 787 L779 874 L861 971 L832 1025 Q916 1187 669 1182 L652 1200Z']
import { computed } from 'vue'
const query = matchMedia('(max-width:760px),(max-aspect-ratio: 1/1)')
const small = ref(query.matches)
const resize = () => small.value = query.matches
onMounted(()=>query.addEventListener('change',resize))
onUnmounted(()=>query.removeEventListener('change',resize))
const en=['Qian','Momo','Ahua','Deng','Sama'],colors=['#52bedc','#edbf35','#51c591','#ef6e77','#638ee8']
const coords=computed(()=>small.value?[[3,54,260,.207,61,466],[2,188,306,.199,193,466],[0,319,309,.19,329,466],[1,105,578,.267,115,764],[4,272,615,.313,280,764]]:[[3,133,371,.419,183,724],[2,447,450,.458,441,705],[0,711,441,.43,720,734],[1,982,379,.546,990,704],[4,1235,450,.605,1249,726]])
const face=[[404,501],[1166,209],[490,257],[238,345],[283,247]]
function position(i){
 const [j,x,y,k]=coords.value[i]
 return 'translate('+(x-face[j][0]*k)+' '+(y-face[j][1]*k)+') scale('+k+')'
}
const waves=computed(()=>small.value?['M-4 431 Q55 448 124 432T265 432T410 434','M-4 731 Q100 706 194 735T408 714']:['M-5 658 C185 761 365 612 583 676S896 645 1049 667 S1335 724 1450 658'])
const swirl=computed(()=>small.value?'M-24 193 Q49 125 107 185 T295 190 Q340 139 415 172':'M-20 440 C166 12 429 296 304 270 S355 125 536 208 M915 198C1125 92 1350 282 1173 266 S1300 19 1500 417')
const active=ref(-1)
const stars=Array.from({length:68},(_,i)=>[Math.sin(i*33)*.5+.5,(i*133)%632+92,.12+(i%7)**2/54])
</script>
<template>
<div class="scrap">
<svg preserveAspectRatio="xMidYMax meet" class="ensemble" :class="{ compact: small }" xmlns="http://www.w3.org/2000/svg" :viewBox="small?'0 98 390 724':'0 74 1440 726'" role="group" aria-label="见习魔女 KOKOME">
<defs>
<clipPath v-for="(path,j) in paths" :key="j" :id="'pose'+j"><path :d="path"/></clipPath>
<clipPath v-for="(w,j) in waves" :key="j" :id="'row'+j"><path :d="w+(j?' V490 H-5Z':' V0 H-5Z')"/></clipPath>
<filter id="edge" x="-20%" y="-20%" width="140%" height="140%"><feMorphology in="SourceAlpha" operator="dilate" radius="8" result="border"/><feFlood flood-color="#fffaf4"/><feComposite in2="border" operator="in"/><feDropShadow dx="0" dy="7" stdDeviation="9" flood-color="#9a3453" flood-opacity=".2"/><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<radialGradient id="rose" gradientUnits="userSpaceOnUse" :cx="small?195:720" cy="243" :r="small?510:815"><stop stop-color="#fff8f6"/><stop offset=".7" stop-color="#fee3ee"/><stop offset="1" stop-color="#f8d6e6"/></radialGradient>
</defs>
<path :d="waves.at(-1)+' H5000 V-900 H-5000 V'+(small?731:658)+' Z'" fill="url(#rose)"/>
<clipPath id="wingLimit"><path :d="waves.at(-1)+' V0 H-5Z'"/></clipPath>
<image clip-path="url(#wingLimit)" href="/wings.webp" :x="small?-80:0" y="75" :width="small?550:1440" height="680" preserveAspectRatio="none" opacity=".55" style="mix-blend-mode:multiply"/>
<g fill="none" pointer-events="none">
<path :d="swirl" stroke="#fff" stroke-width="3"/><path class="stitch" :d="swirl" stroke="#ca7895" stroke-width="1.5" transform="translate(0 6)" stroke-dasharray="2 7"/>
<path v-for="t in small?['translate(343 126) scale(.35)']:['translate(1169 188) rotate(23) scale(.85)','translate(222 201) rotate(-16) scale(.75)']" :key="t" :transform="t" stroke="#c76281" stroke-width="3" stroke-linecap="round" d="M0 0 C-57 -73 -58 24 -4 1 C18 -51 79 -21 5 3 M-2 0 C-7 9 -1 34 -28 54 M2 0 Q5 32 22 42"/>
</g>
<g v-for="([x,y,k],n) in stars" :key="n" :transform="'translate('+x*(small?390:1440)+' '+y+') scale('+k*(small?.6:1)+')'"><path class="glint" :style="{animationDelay:-n*.31+'s'}" :fill="n%3?'white':'#da829a'" d="M0 -19 Q1 -1 13 0Q1 1 0 19Q-1 1 -13 0Q-1 -1 0 -19Z"/></g>
<image v-if="!small" x="665" y="83" width="110" height="34" href="/photos/home/office.png" opacity=".76"/>
<g :transform="small?'translate(195 137) scale(.58)':'translate(720 147) scale(.92)'" text-anchor="middle" fill="#9f4269" style="filter:drop-shadow(1px 2px white)">
<text style="font:600 34px 'Noto Serif SC';letter-spacing:8px" x="4">见习魔女</text>
<text style="font:80px Crown;letter-spacing:-4px" y="76">KOKOME</text>
</g>
<g v-for="i in small?[2,1,0,3,4]:[3,2,1,0,4]" :key="'fig'+i" :clip-path="small&&i>=3?'url(#row1)':'url(#row0)'">
<router-link custom :to="'/member/'+members[i].id" v-slot="{href,navigate}">
<a :href="href" @click="navigate" tabindex="-1" :aria-label="members[i].name" @pointerenter="$event.pointerType==='mouse' && (active=i)" @pointerleave="$event.pointerType==='mouse' && (active=-1)">
<g :transform="position(i)"><g filter="url(#edge)" class="pose" :class="{lift:active===i}">
<image pointer-events="none" v-if="i===1" href="/photos/pink/palm.png" width="1199" height="1312" transform="translate(934 0) rotate(34) scale(.224) translate(-633 -900)"/>
<image :width="i===4?600:1600" :height="i===4?705:1200" :href="i===4?'/photos/home/xueji.webp':'/photos/pink/'+coords[i][0]+'.webp'" :clip-path="i===4?undefined:'url(#pose'+coords[i][0]+')'"/>
</g></g></a></router-link></g>
<g pointer-events="none">
<path v-for="t in small?['translate(61 178) scale(.36)','translate(205 552) scale(.42)']:['translate(315 442) rotate(18) scale(.69)','translate(1146 363) rotate(-18) scale(.66)']" :key="t" :transform="t" :stroke="small?'#bf6085':'white'" stroke-width="3" fill="none" d="M0 36 C-68 -22 -13 -45 1 -5 C17 -56 68 -28 -2 39 M-41 -14l-10 -7M-29 -34l-2 -11 M37 -28l10 -8"/>
<g v-for="w in waves" :key="w" fill="none"><path :d="w" stroke="#fffdf8" :stroke-width="small?6:10"/><path :d="w" stroke="#cc6886" transform="translate(0 8)" stroke-dasharray="3 6"/></g>
</g>
<router-link v-for="(m,i) in members" :key="m.id" custom :to="'/member/'+m.id" v-slot="{href,navigate}">
<a :href="href" @click="navigate" @pointerenter="$event.pointerType==='mouse' && (active=i)" @pointerleave="$event.pointerType==='mouse' && (active=-1)" @focus="$event.target.matches(':focus-visible') && (active=i)" @blur="active=-1" :aria-label="m.name">
<g :transform="'translate('+coords[i][4]+' '+coords[i][5]+') scale('+(small?.7:1)+')'" text-anchor="middle">
<rect x="-74" y="-28" width="148" height="70" fill="transparent"/>
<path :fill="colors[i]" transform="translate(-42 -15) scale(.77)" d="M12 22C5 16 0 12 0 6.5A6.4 6.4 0 0 1 12 3.4A6.4 6.4 0 0 1 24 6.5C24 12 19 16 12 22Z"/>
<text x="13" :fill="active===i?'#bb376c':'#5b3352'" style="font:600 26px 'Noto Serif SC';letter-spacing:3px">{{m.name}}</text>
<text y="30" fill="#8e3d61" style="font:27px Pen">{{en[i]}}</text>
<text v-if="m.guest" y="53" font-size="16" fill="#96556d">飞行成员</text>
</g></a></router-link>
</svg>
<div class="signoff"><p>初披露　2024.11.02</p><Social :links="groupLinks"/><SiteCredit/></div>
</div>
</template>
