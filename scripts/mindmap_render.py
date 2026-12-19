"""原版の MindNode 風ノード図を、案件設定だけ差し替えて描く。"""
import html, json, re



def _script_json(value):
    """<script> の中に置く JSON。回答（外部の文）に「</script>」「<!--」があってもタグを抜け出さないよう、
    JavaScript の文字列として同じ意味の書き方（<\\/ と <\\!--）に替える。該当が無ければ json.dumps と同じ出力。"""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")

def _quoted(words):
    return "」「".join(words)


def _design_note(main_words, answer_label):
    words = _quoted(main_words)
    return """デザイン方針
- 形: 左端に入口（1往復目の質問）を置き、右へ枝分かれするマインドマップ。親の右端から子の左端へ曲線で結び、根に近い枝ほど太くする
- つながり: 入口 → 1往復目の回答 → その回答を見て送った次の質問 → その回答 …。列は往復と質問／回答の別でそろえる
- 色: 枝と箱は2色。「{words}」が出た回答へ至る道筋は赤、それ以外は灰色
- ラベル: 回答の箱に「{answer_label}」、質問の箱に「質問」。回答の箱に Web検索の有無。「Web検索あり」を押すと引用元の一覧
- 開閉: 箱の右の丸で子を閉じる・開く（閉じた丸に隠れている箱の数）。最初は「{words}」が出た経路だけを開く
- 操作: ドラッグで移動、ホイールで拡大縮小、「全体を表示」
- フォント: Noto Sans JP。文字は12px以上""".format(words=words, answer_label=answer_label)

E = html.escape


def mix(hexc, other, a):
    """hexc を other へ a の割合で寄せた色"""
    c = [int(hexc[i:i + 2], 16) for i in (1, 3, 5)]; o = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * a):02X}" for x, y in zip(c, o))


CSS = """
body{font-family:'Noto Sans JP',sans-serif;color:#1F2933;margin:0;background:#fff;font-size:14px;line-height:1.7}
main{max-width:1240px;margin:0 auto;padding:28px 24px 24px}
h1{color:#1F3A5F;font-size:22px;margin:0 0 14px;line-height:1.5}
h2{color:#1F3A5F;font-size:17px;border-bottom:2px solid #1F3A5F;padding-bottom:4px;margin:40px 0 14px}
h3{color:#1F3A5F;font-size:14px;margin:16px 0 6px}
.box{background:#E7EDF6;border-left:4px solid #1F3A5F;padding:12px 18px;border-radius:4px;margin:12px 0}
.box p,.box li{margin:3px 0}ul{margin:4px 0 4px 20px;padding:0}
.note{color:#52606D;font-size:12.5px}a{color:#1F3A5F}
.stat{display:flex;gap:10px;flex-wrap:wrap;margin:8px 0}
.stat div{background:#E7EDF6;border-radius:4px;padding:8px 16px;min-width:120px}
.stat div.h{background:#fff;border:3px solid #DC2626}.stat div.w{background:#fff;border:2px solid #1F3A5F}
.stat b{display:block;font-size:24px;color:#1F3A5F;line-height:1.3}.stat div.h b{color:#DC2626}.stat span{font-size:12px;color:#52606D}
.two{display:grid;grid-template-columns:minmax(0,0.8fr) minmax(0,1.2fr);gap:20px}
.tbw{overflow-x:auto;max-width:100%}.tb{border-collapse:collapse;font-size:12.5px;margin:4px 0;font-variant-numeric:tabular-nums}.stat b{font-variant-numeric:tabular-nums}.tb td:first-child,.tb th{white-space:nowrap}.tb th{background:#1F3A5F;color:#fff;font-weight:700}
div.legend{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;margin:6px 0}
.legend .k{display:inline-block;width:26px;height:14px;border-radius:4px;vertical-align:middle;margin-right:5px}
.k.web{background:#52606D}.k.noweb{background:#fff;border:1px solid #C9D3E0;box-sizing:border-box}p.legend .k{margin:0 6px 0 0}
.sw{display:inline-flex;align-items:center;font-size:12.5px;color:#1F2933}
mark.kw{background:transparent;color:inherit;border:2px solid #DC2626;border-radius:3px;padding:0 2px;font-weight:700}
/* マインドマップ */
.top{display:flex;align-items:center;gap:16px;height:48px;padding:0 16px;border-bottom:1px solid #C9D3E0;background:#fff;position:sticky;top:0;z-index:5;box-sizing:border-box}
.top .ttl{font-weight:700;color:#1F3A5F;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.tabs{display:flex;gap:6px;margin-left:auto;flex:none}
.tab{font:inherit;font-size:13px;border:1px solid #1F3A5F;background:#fff;color:#1F3A5F;border-radius:4px;padding:4px 14px;cursor:pointer}
.tab:hover{background:#E7EDF6}.tab[aria-selected="true"]{background:#1F3A5F;color:#fff}
[hidden]{display:none!important}
#tab-map{display:flex;flex-direction:column;height:calc(100vh - 48px);padding:6px 16px 12px;box-sizing:border-box}
#tab-map .legend{margin:2px 0}#tab-map .ctl{margin:4px 0 8px}
.ctl{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 10px;align-items:center}
.ctl button{font:inherit;font-size:13px;background:#fff;color:#1F3A5F;border:1px solid #1F3A5F;border-radius:4px;padding:3px 12px;cursor:pointer}
.ctl button:hover{background:#E7EDF6}.ctl .hint{font-size:12px;color:#52606D}
.map{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:12px;flex:1;min-height:0}
.vp{position:relative;overflow:hidden;border:1px solid #C9D3E0;border-radius:6px;background:#FBFCFD;cursor:grab;touch-action:none}
.vp.drag{cursor:grabbing}
.stage{position:absolute;left:0;top:0;transform-origin:0 0}
.stage svg{position:absolute;left:0;top:0;overflow:visible;pointer-events:none}
.cols{position:absolute;left:0;top:0;right:0;height:28px;background:#F1F4F8;border-bottom:1px solid #C9D3E0;pointer-events:none;z-index:2;overflow:hidden}
.col{position:absolute;top:5px;left:0;font-size:12px;color:#52606D;font-weight:700;white-space:nowrap}
.glab{position:absolute;font-size:12.5px;font-weight:700;white-space:nowrap;line-height:1.4;background:#fff;border:1px solid currentColor;border-radius:10px;padding:1px 8px;z-index:1}
.glab span{font-weight:400;font-size:12px;margin-left:6px}
.nd{position:absolute;left:0;top:0;width:max-content}
.bx{display:block;font:inherit;text-align:left;cursor:pointer;border-radius:8px;padding:5px 11px 6px;max-width:240px;min-width:90px;box-sizing:border-box;line-height:1.5;color:#1F2933}
.nd.q .bx{background:var(--t);border:1px solid var(--t2)}
.nd.a .bx{background:#fff;border:1.5px solid var(--c)}
.nd.a.hit .bx{border:3px solid #DC2626;padding:3px 9px 4px}
.nd.root .bx{background:#fff;color:#1F2933;border:2px solid #9AA5B1;border-radius:20px;padding:7px 17px;max-width:260px}.nd.root.hp .bx{border-color:#DC2626}
.nd.hp{--c:#DC2626;--t:#FDECEC;--t2:#F3A5A5}
.bx:hover{filter:brightness(0.97)}.nd.sel .bx{outline:2px solid #1F3A5F;outline-offset:2px}
.bx .tx{display:block;font-size:13px}.nd.q .bx .tx{font-weight:700}
.bx .lb{display:block;font-size:12px;opacity:.85}
.mk{display:inline-block;white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis;box-sizing:border-box;vertical-align:top;font-size:12px;line-height:1.45;border-radius:4px;padding:0 5px;margin:3px 4px 0 0;border:1px solid #9AA5B1;color:#3E4C59;background:#fff}
.mk.hitm{background:#DC2626;border-color:#DC2626;color:#fff;font-weight:700}
.mk.web{background:#52606D;border-color:#52606D;color:#fff;cursor:pointer}.mk.web:hover{text-decoration:underline}.mk.noweb{background:#fff;border-color:#D5DCE5;color:#7B8794}
.mk.ref{border:0;padding:0;background:transparent;color:#7B8794}
.side table.src{border-collapse:collapse;width:100%;font-size:12.5px;margin:6px 0}.side table.src td,.side table.src th{border:1px solid #D5DCE5;padding:4px 6px;vertical-align:top;text-align:left;word-break:break-all}.side table.src th{background:#F1F4F8;font-weight:700;color:#3E4C59;white-space:nowrap}
.mk.ash-a{background:#1F3A5F;border-color:#1F3A5F;color:#fff}.mk.ash-w{background:#fff;border-color:#1F3A5F;color:#1F3A5F}
.mk.ash-n{color:#52606D}.mk.ash-u{color:#DC2626;border-color:#DC2626}
.tg{position:absolute;top:50%;left:100%;margin-left:2px;transform:translateY(-50%);width:24px;height:24px;padding:0;border:0;background:transparent;cursor:pointer;font:inherit;font-size:12px;font-weight:700;color:#fff;box-sizing:border-box}
.tg::before{content:"";position:absolute;left:4px;top:4px;width:16px;height:16px;box-sizing:border-box;border-radius:50%;border:2px solid var(--c);background:#fff}
.tg.closed{width:auto;min-width:28px;height:24px;padding:0 8px;margin-left:4px;background:var(--c);line-height:24px;border-radius:12px}.tg.closed::before{display:none}
.nd.root .tg{--c:#1F3A5F}
.nd.stub .bx{background:#fff;border:1px dashed var(--c);color:var(--ink);font-size:12.5px;padding:3px 10px;border-radius:8px;min-width:0;white-space:nowrap;max-width:none}
.side{border:1px solid #C9D3E0;border-radius:6px;overflow:auto;padding:12px 16px;background:#fff}
.side .hd{display:flex;justify-content:space-between;gap:8px;align-items:flex-start;border-bottom:1px solid #C9D3E0;padding-bottom:6px;margin-bottom:6px}
.side .hd b{color:#1F3A5F;font-size:14px;line-height:1.5}
.side .hd button{font:inherit;font-size:12px;background:#fff;color:#1F3A5F;border:1px solid #1F3A5F;border-radius:4px;padding:1px 8px;cursor:pointer;flex:none}
.side .sbtn{font:inherit;font-size:12.5px;background:#fff;color:#1F3A5F;border:1px solid #1F3A5F;border-radius:4px;padding:2px 10px;cursor:pointer}
.side pre{white-space:pre-wrap;font:inherit;font-size:13px;margin:8px 0 0;line-height:1.75}
.side .hitline{color:#fff;background:#DC2626;padding:0 4px;border-radius:3px;font-size:12px}
.side .sent{background:#F4F6F8;border-radius:4px;padding:6px 10px;margin:6px 0;font-size:13px}
@media (max-width:900px){.two{grid-template-columns:minmax(0,1fr)}#tab-map{height:auto}.map{grid-template-columns:1fr;flex:none}.vp{height:70vh}.side{max-height:60vh}}
"""

JS = r"""
const byId={}; NODES.forEach(n=>{n.kids=[];byId[n.id]=n;});
NODES.forEach(n=>{if(n.p) byId[n.p].kids.push(n);});
const root=byId.root, vp=document.getElementById('vp'), stage=document.getElementById('stage'), svg=document.getElementById('lines');
const GAP=70, ROOTGAP=330, SPLIT=96, ROWGAP=8, GROUPGAP=26, TOP=44;
const W=[0,4.5,3.4,2.8,2.4,2.1,1.9,1.7,1.6,1.5,1.4];
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);}
function markKw(s){return s.replace(/(__MARK_PATTERN__)/g,'<mark class="kw">$1</mark>');}
function desc(n){return n.kids.reduce((s,k)=>s+1+desc(k),0);}
const colEls=[], gEls=[], colsEl=document.getElementById('cols'); let CX=[];
NODES.forEach(n=>{
  const g=n.g>=0?GROUPS[n.g]:null;
  const el=document.createElement('div');
  el.className='nd '+n.k+(n.hit?' hit':'')+(n.hot?' hp':'')+(n.id==='root'?' root':'');
  if(g&&!n.hot){el.style.setProperty('--c',g.color);el.style.setProperty('--t',g.tint);el.style.setProperty('--t2',g.tint2);}
  el.dataset.id=n.id; el.dataset.kind=n.k; el.dataset.chat=n.chat; el.dataset.t=n.t; el.dataset.parent=n.p;
  const b=document.createElement('button'); b.className='bx'+(n.k==='a'?' ans':'');
  b.innerHTML=(n.lb?'<span class="lb">'+esc(n.lb)+'</span>':'')+'<span class="tx">'+esc(n.tx)+'</span>'+n.mk.map(m=>'<span class="mk '+m[0]+'">'+esc(m[1])+'</span>').join('');
  b.addEventListener('click',e=>{if(e.target.closest('.mk.web'))showSrc(n);else show(n);}); el.appendChild(b);
  if(n.kids.length){const t=document.createElement('button'); t.className='tg'; t.addEventListener('click',()=>toggle(n)); el.appendChild(t); n.tgEl=t; n.nd=desc(n);}
  n.el=el; stage.appendChild(el);
});
let maxD=0; NODES.forEach(n=>maxD=Math.max(maxD,n.d));
for(let d=0;d<=maxD;d++){const c=document.createElement('div');c.className='col';c.textContent=d===0?'入口（1往復目の質問）':(d%2?((d+1)/2)+'往復目の回答':(d/2+1)+'往復目の質問');colsEl.appendChild(c);colEls.push(c);}
GROUPS.forEach((g,i)=>{const c=document.createElement('div');c.className='glab';c.style.color=g.ink;c.innerHTML=esc(g.name)+'<span>'+g.n+'チャット'+(g.hits?'・__MAIN_SLASH__ '+g.hits:'')+'</span>';stage.appendChild(c);gEls.push(c);});
(function hb(n){n.hb=n.kids.reduce((a,k)=>hb(k)||a,false);return n.hb||!!n.hit;})(root);  // hb: この箱より先に__MAIN_DOT__の回答がある
const STUBS=GROUPS.map((g,i)=>{const el=document.createElement('div');el.className='nd stub';el.style.setProperty('--c',g.color);el.style.setProperty('--ink',g.ink);
  const b=document.createElement('button');b.type='button';b.className='bx';el.appendChild(b);stage.appendChild(el);
  const st={id:'stub'+i,stub:true,d:1,g:i,kids:[],el,b,hot:0,all:false,n:root.kids.filter(k=>k.g===i).length,nh:root.kids.filter(k=>k.g===i&&k.hot).length};
  b.addEventListener('click',()=>keep(st,()=>{st.all=!st.all;layout();}));return st;});
function initState(){NODES.forEach(n=>n.open=n.id==='root'||n.hb);STUBS.forEach(s=>s.all=false);}
function allState(){NODES.forEach(n=>n.open=true);STUBS.forEach(s=>s.all=true);}
const vis=n=>!n.open?[]:n.id!=='root'?n.kids:STUBS.flatMap(st=>[...n.kids.filter(k=>k.g===st.g&&(st.all||k.hot)),st]);
let S=1,TX=0,TY=0, shown=[];
function apply(){stage.style.transform='translate('+TX+'px,'+TY+'px) scale('+S+')';let last=-1e9;colEls.forEach((c,d)=>{if(CX[d]==null||c.style.display==='none'&&!c.dataset.on)return;const nx=d+1<CX.length?CX[d+1]*S+TX:1e9;let x=CX[d]*S+TX;
  if(x<4)x=Math.min(4,nx-c.offsetWidth-12);const ok=x>=-c.offsetWidth/2&&x>=last+8;c.style.visibility=ok?'':'hidden';c.style.transform='translate('+x+'px,0)';if(ok)last=x+c.offsetWidth;});}
function layout(){
  NODES.forEach(n=>n.el.style.display='none'); STUBS.forEach(s=>s.el.style.display='none'); shown=[];
  STUBS.forEach(s=>{const hid=s.all?0:s.n-s.nh;s.b.textContent=hid?'＋ ほか '+hid+'チャットを表示':(s.nh?'－ __MAIN_DOT__が出た回だけにする':'－ このまとまりを閉じる');});
  (function walk(n){shown.push(n);n.el.style.display='';vis(n).forEach(walk);})(root);
  shown.forEach(n=>{if(n.tgEl){const c=!n.open;n.tgEl.classList.toggle('closed',c);n.tgEl.textContent=c?n.nd:'';n.tgEl.setAttribute('aria-label',c?'閉じている箱 '+n.nd+' 個を開く':'この先を閉じる');n.tgEl.title=c?'この先の箱 '+n.nd+' 個を開く':'この先を閉じる';}});
  shown.forEach(n=>{n.w=n.el.offsetWidth;n.h=n.el.offsetHeight;});
  const cw=[]; shown.forEach(n=>cw[n.d]=Math.max(cw[n.d]||0,n.w));
  const cx=[0]; for(let d=1;d<cw.length;d++) cx[d]=cx[d-1]+cw[d-1]+(d===1?ROOTGAP:GAP);
  const gap=(a,b)=>a.g!==b.g&&a.d===1?GROUPGAP:ROWGAP;
  (function sub(n){const ks=vis(n);let s=0;ks.forEach((k,i)=>{s+=sub(k)+(i?gap(ks[i-1],k):0);});n.kh=s;n.sh=Math.max(n.h,s);return n.sh;})(root);
  (function place(n,top){n.x=cx[n.d];const ks=vis(n);if(!ks.length){n.y=top+(n.sh-n.h)/2;return;}
    let y=top+(n.sh-n.kh)/2;ks.forEach((k,i)=>{if(i)y+=gap(ks[i-1],k);place(k,y);y+=k.sh;});
    const c=(ks[0].y+ks[0].h/2+ks[ks.length-1].y+ks[ks.length-1].h/2)/2;n.y=c-n.h/2;})(root,TOP);
  shown.forEach(n=>n.el.style.transform='translate('+n.x+'px,'+n.y+'px)');
  CX=cx; colEls.forEach((c,d)=>{c.style.display=cw[d]?'':'none';c.dataset.on=cw[d]?'1':'';});
  // 線
  let base='',hot='';
  const P=(x1,y1,x2,y2)=>{const m=(x2-x1)/2;return 'M'+x1+','+y1+' C'+(x1+m)+','+y1+' '+(x2-m)+','+y2+' '+x2+','+y2;};
  const path=(d,col,w)=>'<path d="'+d+'" fill="none" stroke="'+col+'" stroke-width="'+w+'" stroke-linecap="round"/>';
  const rx=root.x+root.w, ry=root.y+root.h/2, ks=vis(root), J=(cx[1]||0)-SPLIT;
  GROUPS.forEach((g,i)=>{const m=ks.filter(k=>k.g===i);const el=gEls[i];
    if(!m.length){el.style.display='none';return;} el.style.display='';
    const gy=(m[0].y+m[0].h/2+m[m.length-1].y+m[m.length-1].h/2)/2;
    base+=path(P(rx,ry,J,gy),g.color,6.5);
    m.forEach(k=>{const ky=k.y+k.h/2;if(k.stub){base+=path(P(J,gy,k.x,ky),g.color,1.6).replace('/>',' stroke-dasharray="4 4"/>');return;}base+=path(P(J,gy,k.x,ky),g.color,W[1]);
      if(k.hot) hot+=path(P(rx,ry,J,gy)+' '+P(J,gy,k.x,ky).replace(/^M[^ ]+ /,'L'+J+','+gy+' '),'#DC2626',2.6);});
    el.style.transform='translate('+(J-6)+'px,'+gy+'px) translate(-100%,-50%)';
  });
  shown.forEach(n=>{if(n.d<1||!n.p||n.p==='root')return;const p=byId[n.p];const g=GROUPS[n.g];
    const d=P(p.x+p.w,p.y+p.h/2,n.x,n.y+n.h/2);const w=W[Math.min(n.d,W.length-1)];
    if(n.hot) hot+=path(d,'#DC2626',Math.max(w,2.4)); else base+=path(d,g.color,w);});
  svg.innerHTML=base+hot;
}
function bounds(){let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;shown.forEach(n=>{x0=Math.min(x0,n.x);y0=Math.min(y0,n.y);x1=Math.max(x1,n.x+n.w+40);y1=Math.max(y1,n.y+n.h);});return {x0:Math.min(x0,0),y0:Math.min(y0,0),x1,y1};}
function fit(){const b=bounds(),r=vp.getBoundingClientRect();S=Math.min((r.width-32)/(b.x1-b.x0),(r.height-50)/(b.y1-b.y0),1.2);TX=16-b.x0*S+((r.width-32)-(b.x1-b.x0)*S)/2;TY=34-b.y0*S;apply();}
function firstView(){const b=bounds(),r=vp.getBoundingClientRect();S=Math.max(0.55,Math.min(1,(r.width-32)/(b.x1-b.x0),(r.height-50)/(b.y1-b.y0)));TX=16-b.x0*S;TY=S*(b.y1-b.y0)<=r.height-50?34-b.y0*S:r.height/2-(root.y+root.h/2)*S;apply();}
function keep(n,fn){const sx=n.x*S+TX,sy=n.y*S+TY;fn();TX=sx-n.x*S;TY=sy-n.y*S;apply();}
function toggle(n){keep(n,()=>{n.open=!n.open;layout();});}
function zoomAt(f,mx,my){const ns=Math.min(2.5,Math.max(0.06,S*f));TX=mx-(mx-TX)*ns/S;TY=my-(my-TY)*ns/S;S=ns;apply();}
function zoomBtn(f){const r=vp.getBoundingClientRect();zoomAt(f,r.width/2,r.height/2);}
vp.addEventListener('wheel',e=>{e.preventDefault();const r=vp.getBoundingClientRect();zoomAt(Math.exp(-e.deltaY*0.0015),e.clientX-r.left,e.clientY-r.top);},{passive:false});
let drag=null,moved=false;
vp.addEventListener('pointerdown',e=>{if(e.button!==0)return;drag={x:e.clientX,y:e.clientY,tx:TX,ty:TY,id:e.pointerId};moved=false;});
vp.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(!moved&&Math.hypot(dx,dy)>4){moved=true;vp.setPointerCapture(drag.id);vp.classList.add('drag');}
  if(moved){TX=drag.tx+dx;TY=drag.ty+dy;apply();}});
const endDrag=()=>{drag=null;vp.classList.remove('drag');};
vp.addEventListener('pointerup',endDrag);vp.addEventListener('pointercancel',endDrag);
vp.addEventListener('click',e=>{if(moved){e.stopPropagation();e.preventDefault();moved=false;}},true);
const side=document.getElementById('side'), sideHint=side.innerHTML;
function show(n){
  document.querySelectorAll('.nd.sel').forEach(x=>x.classList.remove('sel'));n.el.classList.add('sel');
  const d=DATA[n.key]; let h='';
  if(n.k==='a'){
    const ws=d.web?'<p class="note">Web検索あり（'+esc(d.websrc==='sources.json'?'保存時に出典を記録':'本文の出典の印から判定')+'）：'+d.sites.map(x=>x.url?'<a href="'+esc(x.url)+'" target="_blank" rel="noopener">'+esc(x.label||x.domain)+(x.title?'「'+esc(x.title)+'」':'')+'</a>':esc(x.label||x.domain)).join('・')+'</p>':'';
    h='<div class="sent">送った文：「'+esc(d.sent)+'」</div>'+ws+'<p class="note">'+esc(d.summary)+(d.hit?' <span class="hitline">「'+esc(d.hit)+'」が本文に出現</span>':'')+'</p><pre>'+markKw(esc(d.text))+'</pre>';
  } else {
    h='<div class="sent">送った文：「'+esc(d.sent)+'」</div>'+(d.pre?'<p class="note">添えた答え（前の回答の聞き返しへの答え）：'+esc(d.pre)+'</p><p class="note">質問の部分：'+esc(d.q)+'</p>':'')+'<p class="note">'+esc(d.note)+'</p>';
  }
  side.innerHTML='<div class="hd"><b>'+esc(d.title)+'</b><button type="button" id="sideclose">閉じる</button></div>'+h;
  document.getElementById('sideclose').addEventListener('click',()=>{side.innerHTML=sideHint;n.el.classList.remove('sel');});
  side.scrollTop=0;
}
function showSrc(n){
  document.querySelectorAll('.nd.sel').forEach(x=>x.classList.remove('sel'));n.el.classList.add('sel');
  const d=DATA[n.key], nourl=d.sites.some(x=>!x.url);
  let h='<div class="hd"><b>引用元の一覧（'+d.sites.length+'件）：'+esc(d.title)+'</b><button type="button" id="sideclose">閉じる</button></div>'
    +'<p class="note">'+esc(d.websrc==='sources.json'?'回答を保存したときに、出典の印から引用元を記録しました。':'本文に残った出典の印から判定しました。')+'</p>'
    +(nourl?'<p class="note">'+esc(URLMISS[0])+'</p>':'')
    +'<table class="src"><tr><th>サイト名</th><th>ページ名</th><th>URL</th></tr>'
    +d.sites.map(x=>'<tr><td>'+esc(x.label||x.domain||'')+'</td><td>'+esc(x.title||'－')+'</td><td>'+(x.url?'<a href="'+esc(x.url)+'" target="_blank" rel="noopener">'+esc(x.url)+'</a>':esc(URLMISS[1]))+'</td></tr>').join('')+'</table>'
    +'<p><button type="button" id="sidefull" class="sbtn">この回答の全文を見る</button></p>';
  side.innerHTML=h;side.scrollTop=0;
  document.getElementById('sideclose').addEventListener('click',()=>{side.innerHTML=sideHint;n.el.classList.remove('sel');});
  document.getElementById('sidefull').addEventListener('click',()=>show(n));
}
function initial(){initState();layout();firstView();}
function openAll(){allState();layout();fit();}
document.getElementById('b-fit').addEventListener('click',fit);
document.getElementById('b-all').addEventListener('click',openAll);
document.getElementById('b-init').addEventListener('click',initial);
document.getElementById('b-in').addEventListener('click',()=>zoomBtn(1.25));
document.getElementById('b-out').addEventListener('click',()=>zoomBtn(0.8));
const tabMap=document.getElementById('tab-map'), tabSum=document.getElementById('tab-sum'); let laid=false;
function showTab(t){const m=t!=='sum';tabMap.hidden=!m;tabSum.hidden=m;
  document.querySelectorAll('.tab').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.tab===(m?'map':'sum'))));
  if(m){if(!laid){laid=true;initial();}else keep(root,layout);} else window.scrollTo(0,0);
  history.replaceState(null,'',m?location.pathname+location.search:'#summary');}
document.querySelectorAll('.tab').forEach(b=>b.addEventListener('click',()=>showTab(b.dataset.tab)));
showTab(location.hash==='#summary'?'sum':'map');
(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>{if(laid&&!tabMap.hidden)keep(root,layout);});
"""


URL_MISSING_OLD = ("URL は未取得（測定時に保存していなかったため）。サイト名だけを表示しています。", "未取得")


def _js_pattern(words):
    return "|".join(re.sub(r"([\\^$.*+?()\[\]{}|/])", r"\\\1", word) for word in words)


def render(*, title, head_html, nodes, data, groups, main_words, sub_words,
           answer_label, url_missing=URL_MISSING_OLD, reference_label="",
           show_reference=False, highlight_color="#DC2626", entry_variant=True):
    """原版の nodes/data 契約を保ったまま、表示語だけ設定値へ差し替える。"""
    gs = [{**g, "tint": mix(g["color"], "#FFFFFF", 0.84), "tint2": mix(g["color"], "#FFFFFF", 0.55), "ink": mix(g["color"], "#000000", 0.32)} for g in groups]
    js_data = (f"const NODES={_script_json(nodes)};\nconst DATA={_script_json(data)};\n"
               f"const GROUPS={_script_json(gs)};\nconst URLMISS={_script_json(list(url_missing))};\n")
    main_quoted = _quoted(main_words)
    main_dot = "・".join(main_words)
    main_slash = "/".join(main_words)
    all_quoted = _quoted(list(main_words) + list(sub_words))
    sub_quoted = _quoted(sub_words)
    js = (JS.replace("__MARK_PATTERN__", _js_pattern(list(main_words) + list(sub_words)))
          .replace("__MAIN_SLASH__", main_slash).replace("__MAIN_DOT__", main_dot)
          .replace("#DC2626", highlight_color))
    css = CSS.replace("#DC2626", highlight_color)
    doc = f'''<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<!--
{E(_design_note(main_words, answer_label))}
-->
<title>{E(title)}</title>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;700&display=swap" rel="stylesheet">
<style>{css}</style></head><body>
<header class="top"><span class="ttl">{E(title)}</span><nav class="tabs" role="tablist"><button type="button" class="tab" role="tab" data-tab="map" aria-controls="tab-map">ノード図</button><button type="button" class="tab" role="tab" data-tab="sum" aria-controls="tab-sum">概要（どれだけ調査したか・図の読み方）</button></nav></header>
<section id="tab-map" role="tabpanel">
<div class="legend"><span class="sw"><span class="k" style="border:3px solid {highlight_color};background:#fff"></span>「{main_quoted}」が本文に出た回答（赤い枝と箱はそこへ至る道筋。それ以外は灰色）</span><span class="sw"><span class="k web"></span>Web検索あり（後ろは引用元のサイト名。押すと引用元の一覧）</span><span class="sw"><span class="k noweb"></span>Web検索なし</span><span class="sw" style="color:#7B8794">参考：直前の回答に無い話題＝2往復目の候補から外した質問（結果は参考）</span><span class="sw">最初は「{main_quoted}」が出た経路だけを開いています。「＋ ほか Nチャットを表示」でそのまとまりの残りの回、箱の右の丸でその先を開閉（数字は閉じている箱の数）</span></div>
<div class="ctl"><button type="button" id="b-fit">全体を表示</button><button type="button" id="b-all">すべて開く</button><button type="button" id="b-init">最初の表示に戻す（{main_dot}が出た経路だけ）</button><button type="button" id="b-in" aria-label="拡大">＋</button><button type="button" id="b-out" aria-label="縮小">－</button><span class="hint">ドラッグで移動、ホイールで拡大・縮小。箱を押すと右の欄に全文が出ます。</span></div>
<div class="map"><div class="vp" id="vp"><div class="cols" id="cols"></div><div class="stage" id="stage"><svg id="lines" width="1" height="1"></svg></div></div>
<aside class="side" id="side"><p class="note">箱を押すと、ここに送った文と回答の全文が出ます。質問の箱を押すと、送った文と添えた答えが出ます。</p></aside></div>
</section>
<main id="tab-sum" role="tabpanel" hidden>
{head_html}
</main>
<script>
{js_data}{js}</script></body></html>'''
    if not entry_variant:
        return doc
    old_legend = ('<span class="sw" style="color:#7B8794">参考：直前の回答に無い話題＝2往復目の候補から外した質問（結果は参考）</span>'
                  '<span class="sw">最初は「{0}」が出た経路だけを開いています。「＋ ほか Nチャットを表示」でそのまとまりの残りの回、箱の右の丸でその先を開閉（数字は閉じている箱の数）</span>').format(main_quoted)
    reference = (f'<span class="sw" style="color:#7B8794">「{reference_label}」＝直前の回答に出ていない話題を聞いた質問（その先の結果は参考）</span>'
                 if show_reference else "")
    new_legend = ('<span class="sw" style="color:#7B8794">「終了：医療の話題」＝3往復目に進まなかった枝</span>' + reference +
                  '<span class="sw">最初は「{0}」が出た経路だけを開いています。「すべて開く」で全体、箱の右の丸でその先を開閉（数字は閉じている箱の数）。箱を押すと右の欄で回答の全文が読めます</span>').format(all_quoted)
    old_hit_legend = f'<span class="sw"><span class="k" style="border:3px solid {highlight_color};background:#fff"></span>「{main_quoted}」が本文に出た回答（赤い枝と箱はそこへ至る道筋。それ以外は灰色）</span>'
    new_hit_legend = (f'<span class="sw"><span class="k" style="border:3px solid {highlight_color};background:#fff"></span>「{main_quoted}」が本文に出た回答（赤い枝はそこへ至る道筋。それ以外は灰色）</span>'
                      f'<span class="sw"><span class="k" style="border:3px dashed {highlight_color};background:#fff"></span>「{sub_quoted}」が本文に出た回答（「{main_quoted}」は出ていない）</span>')
    replacements = [
        ("const vis=n=>!n.open?[]:n.id!=='root'?n.kids:STUBS.flatMap(st=>[...n.kids.filter(k=>k.g===st.g&&(st.all||k.hot)),st]);", "const vis=n=>!n.open?[]:n.kids;"),
        ("'</pre>';\n  } else {", "'</pre>'+(d.alt||'');\n  } else {"),
        (old_legend, new_legend),
        ("el.className='nd '+n.k+(n.hit?' hit':'')", "el.className='nd '+n.k+(n.hit?' hit':'')+(n.hit2&&!n.hit?' hit2':'')"),
        ("return n.hb||!!n.hit;", "return n.hb||!!n.hit||!!n.hit2;"),
        (old_hit_legend, new_hit_legend),
        (f'最初の表示に戻す（{main_dot}が出た経路だけ）', f'最初の表示に戻す（{"・".join(list(main_words) + list(sub_words))}が出た経路だけ）'),
        ("</style>", f".nd.a.hit2 .bx{{border:3px dashed {highlight_color};padding:3px 9px 4px}}.mk.hitm2{{border:1px dashed {highlight_color};color:#B91C1C;font-weight:700}}.stat div.h2{{background:#fff;border:3px dashed {highlight_color}}}</style>"),
        ("</style>", "details.alt{border:1px solid #C9D3E0;border-radius:4px;margin:6px 0;padding:4px 10px}details.alt summary{cursor:pointer;font-size:12.5px;color:#1F3A5F}</style>"),
    ]
    for old, new in replacements:
        if doc.count(old) != 1:
            raise AssertionError(old[:80])
        doc = doc.replace(old, new)
    doc = doc.replace("</style>", "h2{margin-top:32px}h4{color:#1F3A5F;font-size:13.5px;margin:12px 0 4px}.tb td.n{text-align:center}.tb td,.tb th{padding:4px 10px;border:1px solid #9AA5B1}</style>", 1)
    return doc
