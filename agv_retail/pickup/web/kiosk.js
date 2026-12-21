const $=id=>document.getElementById(id);
const LATE_S=60;   // 남은 시간이 이 초 이하면 빨간 알약 (수령 확인 뒤 검사 제한 60초와 같음)
$('btn').onclick=()=>fetch('/confirm',{method:'POST'}).then(()=>tick());
function mmss(n){return Math.floor(n/60)+':'+String(n%60).padStart(2,'0');}
async function tick(){try{const s=await (await fetch('/state')).json();
 const st=s.stage;document.body.className=st;
 // 상단 바: IDLE은 '자동 픽업 키오스크' + STEP, 그 외는 STEP·주문번호 + 남은 시간
 const step='STEP '+s.sub;
 if(st==='IDLE'){$('bl').textContent='자동 픽업 키오스크';$('br').textContent=step+' · IDLE';$('br').className='';}
 else{$('bl').textContent=step+(s.order_id?' · '+s.order_id:'');
  if(s.remain_s!=null){$('br').textContent='남은 시간 '+mmss(s.remain_s);$('br').className='pill'+(s.remain_s<=LATE_S?' late':'');}
  else{$('br').textContent='';$('br').className='';}}
 // 닉네임('우비 님' → 우비 + 작은 님), 픽업대 번호
 const nk=(s.nick||'').replace(/\s*님$/,'');
 $('nk').textContent=st==='DONE_EMPTY'?'✓':st==='ALERT'?'!':nk;
 $('nm').style.display=(st==='WAIT_RECEIPT'||st==='CHECKING')&&nk?'':'none';
 $('pill').textContent=(s.pickup_no!=null?s.pickup_no:'')+'번 픽업대';
 // 안내 문구: 시안 문구 우선, 나머지 단계는 서버가 준 m1·m2
 let m1=s.m1,m2=s.m2;
 if(st==='WAIT_RECEIPT'){m1='상품을 꺼낸 뒤 아래 버튼을 눌러 주세요';m2='바구니는 두고 상품만 가져가세요';}
 else if(st==='CHECKING'&&s.check_mode==='receipt'){m1='상품을 <em>모두</em> 꺼내 주세요';m2='바구니가 비면 자동으로 완료됩니다';}
 if(st==='CHECKING'&&s.check_mode==='receipt'||st==='WAIT_RECEIPT')$('m1').innerHTML=m1;else $('m1').textContent=m1;
 $('m2t').textContent=m2||'';
 $('btn').style.display=st==='WAIT_RECEIPT'?'block':'none';
 // 팝업 (준비 중·이미 수령 등 = info 파랑, 알 수 없는 QR = error 빨강)
 const on=!!s.flash;$('dim').style.display=on?'flex':'none';
 $('card').className=s.flash_kind==='info'?'info':'error';
 $('ft').textContent=s.flash||'';$('fs').textContent=s.flash_sub||'';$('fs').style.display=s.flash_sub?'':'none';
 }catch(e){$('bl').textContent='연결 끊김';}}
setInterval(tick,500);tick();
