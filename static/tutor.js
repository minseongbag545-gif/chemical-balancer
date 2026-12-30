'use strict';
(()=>{
 const btn=document.createElement('button'), panel=document.createElement('section');
 btn.textContent=t('AI 화학 도우미');
 document.querySelector('main nav').append(btn);
 panel.className='panel tutor';panel.hidden=true;
 btn.parentNode.after(panel);
 panel.innerHTML=`<div class="actions"><strong id="provider"></strong><select id="level"></select></div>
 <p id="privacy"></p><label for="question">${t('질문 또는 반응식')}</label>
 <textarea id="question" rows="3" maxlength="900" placeholder="Fe + O2 -> Fe2O3"></textarea>
 <div class="actions"><button id="sample">Fe + O₂ → Fe₂O₃</button>
 <label hidden id="upload">${t('사진 선택')} <input type="file" id="photo" accept="image/jpeg,image/png,image/webp"></label>
 <label hidden id="previous"><input type="checkbox" id="include" checked> ${t('이전 식 포함')} <span id="prevEq"></span></label>
 <button id="ask" class="primary">${t('풀이 보기')}</button></div>
 <article aria-live="polite" id="reply"></article><button hidden id="use">${t('식 확인 후 계산기로 보내기')}</button>`;
 for(const name of ['중학생','고등학생','대학생','전문가']) $('level').add(new Option(t(name)));
 let provider='',context='',pending=false;
 const controls=['equation','result','stocks','quantities','batch'].map(id=>id==='equation'?$(id).closest('section'):$(id));
 function show(on){
   panel.hidden=!on;btn.classList.toggle('active',on);
   controls.forEach(el=>el.classList.toggle('tutorHidden',on));
   if(on){
     $('general').classList.remove('active');$('lab').classList.remove('active');
     if($('equation').value&&!$('question').value)$('question').value=$('equation').value;
   }
 }
 for(const id of ['general','lab']) $(id).addEventListener('click',()=>show(false));
 btn.onclick=async()=>{
   if(busy)return;
   show(true);$('ask').disabled=true;
   try{
     provider=(await (await fetch('/api/tutor',{cache:'no-store'})).json()).mode;
     $('provider').textContent={offline:'Σ',cloudflare:'Cloudflare',ollama:'Ollama'}[provider];
     $('privacy').textContent=provider==='offline'?t('AI 미연결 · 완전한 반응식의 계수와 검산만 지원합니다.'):provider==='cloudflare'?t('질문과 사진은 Cloudflare에 전송됩니다. 개인정보는 제외하세요.'):'Ollama · Local';
     $('upload').hidden=provider!=='cloudflare';$('level').hidden=provider==='offline';
     $('ask').disabled=pending;
   }catch{$('privacy').textContent=t('응답 실패 · 연결 또는 사진을 확인하세요.')}
 };
 $('sample').onclick=()=>{$('question').value='Fe + O2 -> Fe2O3';$('photo').value='';$('include').checked=false};
 $("photo").onchange=()=>{if($("photo").files.length)$("include").checked=false};
 async function compress(file){
   if(!file)return '';
   if(file.size>10000000)throw Error();
   const img=await createImageBitmap(file),c=document.createElement('canvas');
   try{
     for(let size of [1400,1100,850,640,480]){
       let ratio=Math.min(1,size/Math.max(img.width,img.height));
       c.width=img.width*ratio;c.height=img.height*ratio;
       const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);
       ctx.drawImage(img,0,0,c.width,c.height);
       const data=c.toDataURL('image/jpeg',.78);
       if(data.length<=56000)return data;
     }
     throw Error();
   }finally{img.close()}
 }
 $('ask').onclick=async()=>{
   if(pending)return;
   let text=$('question').value.trim(),file=provider==='cloudflare'&&$('photo').files[0];
   if(!text&&!file){$('question').focus();return}
   pending=true;$('ask').disabled=true;$('use').hidden=true;
   const out=$('reply');out.textContent='…';
   try{
     let r=await api('tutor',{text,lang:locale.lang,level:$('level').selectedIndex,context:$('include').checked?context:'',image:await compress(file)});
     out.replaceChildren();
     function line(tag,value){let el=document.createElement(tag);el.textContent=value;out.append(el)}
     if(r.result){
       context=r.result.input;
       $('prevEq').textContent=context;$('previous').hidden=provider==='offline';$('include').checked=true;
       line('h2',r.result.balanced);line('strong',t('검산 통과'));
       line('p',r.result.checks.join('  ·  '));$('use').hidden=false;
     }else if(r.candidate||provider==='offline')line('p',t('식 검산 실패')+' '+r.candidate);
     if(r.answer){line('p',r.answer);line('small',t('AI 설명과 생성물은 추정입니다.'))}
     $('photo').value='';
   }catch(e){
     const id=/^(?:(?:CF|LOCAL)-[0-9-]+|TIMEOUT|NETWORK|TRUNCATED|EMPTY|FORMAT|provider|limit|image|vision|input)$/.test(e.message)?e.message:'WEB';
     const ko=id.endsWith('-5035')?'현재 모델은 무료 플랜에서 사용할 수 없습니다.':
       id.endsWith('-3036')?'Cloudflare 일일 무료 한도를 사용했습니다.':
       /^CF-(401|403)/.test(id)?'Cloudflare 인증 또는 권한을 확인하세요.':
       id==='limit'||id.startsWith('CF-429')?'요청 한도 초과':
       id==="TRUNCATED"?"AI 답변이 길어서 잘렸습니다. 짧게 설명해 달라고 요청해 주세요.":id==="EMPTY"?"AI가 최종 답변을 보내지 않았습니다.":
       id==='FORMAT'?'AI 응답이 비어 있거나 형식이 올바르지 않습니다.':
       id==='TIMEOUT'?'AI 응답 시간이 초과되었습니다.':
       id==='image'||file&&id==='WEB'?'사진 크기와 형식을 확인하세요.':'AI 요청 실패';
     out.textContent=(locale.lang==='ko'?ko:'AI request failed')+' ['+id+']';
   }
   finally{pending=false;$('ask').disabled=false}
 };
 $('use').onclick=()=>{$('general').click();$('equation').value=context;$('inspect').click()};
})();
