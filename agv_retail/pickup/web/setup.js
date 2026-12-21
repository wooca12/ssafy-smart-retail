const ref=()=>{const t=Date.now();b.src='/cam/basket.jpg?'+t;q.src='/cam/qr.jpg?'+t;d.src='/cam/diff.jpg?'+t;};
d.onload=()=>{d.style.display='';dn.style.display='none';};
d.onerror=()=>{d.style.display='none';dn.style.display='';};
setInterval(ref,1000);ref();
async function post(u){const r=await fetch(u,{method:'POST'});out.textContent=await r.text();}
setInterval(async()=>{if(out.textContent==='-'||out.textContent.startsWith('{"stage"'))out.textContent=await (await fetch('/state')).text();},2000);
async function ais(){try{const a=await (await fetch('/ai/status')).json();
 document.getElementById('ais').textContent='학습 사진: 빈 '+a.empty+'장 · 상품 '+a.items+'장 · '+(a.trained?('학습됨 '+(a.trained_at||'')+' · 교차 검증 정확도 '+(a.cv_acc!=null?Math.round(a.cv_acc*100)+'%':'-')):'학습 전')+' · 판정 방식 '+a.detector;}catch(e){}}
setInterval(ais,2000);ais();
