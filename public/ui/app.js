const $=s=>document.querySelector(s), main=$('main'), dialog=$('dialog')
let ar=localStorage.lang==='ar', view='ask', info, items=[],saved=new Set(),page=0,filters={},epoch=0,question='',answer=null,busy=false, messages=[],historyKey=''
const t=(en,arabic)=>ar?arabic:en
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const names={ask:['Research','البحث'],archive:['Archive','الأرشيف'],analytics:['Analytics','التحليلات'],saved:['Saved','المحفوظات'],help:['User guide','دليل الاستخدام']}
const labels={Published:'منشور',Draft:'مسودة',Confidential:'سري',Journalist:'صحفي','Editor-in-Chief':'رئيس التحرير',Environment:'البيئة',Health:'الصحة',Science:'العلوم',Space:'الفضاء',Sports:'الرياضة',Culture:'الثقافة',Energy:'الطاقة',Media:'الإعلام',Business:'الأعمال',Economy:'الاقتصاد',Education:'التعليم',Infrastructure:'البنية التحتية',Technology:'التكنولوجيا',Transport:'النقل',Tourism:'السياحة',ar:'العربية',en:'الإنجليزية'}
const label=x=>x==='-'||!x?t('Unspecified','غير محدد'):esc(ar?labels[x]||x:({en:'English',ar:'Arabic'}[x]||x))
const date=x=>x?new Date(x+'T12:00:00').toLocaleDateString(t('en-GB','ar-AE'),{day:'numeric',month:'short',year:'numeric'}):t('Undated','بلا تاريخ')
const promptList=[
 ['How many invoices were in the automated invoice processing pilot?','أين جرى تحليل سجلات الطقس المحاكية؟'],
 ['How many published articles in November 2026?','كم عدد الأخبار المنشورة في نوفمبر ٢٠٢٦؟'],
 ['How many companies were in the export readiness clinic and how many posters were in the research poster exhibition?','كم عدد المواقع في مراجعة استهلاك المياه وعدد المحطات في اختبار لوحات المعلومات؟']
]
function notify(msg){$('#notice').textContent=msg;clearTimeout(notify.timer);notify.timer=setTimeout(()=>$('#notice').textContent='',4000)}
async function api(action,data={}){
 if(window.demoAPI)return window.demoAPI(action,data)
 const res=await fetch(action==='open'?'/open':'/api/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
 if(!res.ok){
 const code=(await res.json().catch(()=>({}))).error
 const errors={access_denied:['This request is outside approved access.','الطلب خارج الصلاحيات المعتمدة.'],usage_limit:['Included usage limit reached.','تم بلوغ حد الاستخدام المشمول.'],provider_failure:['The AI provider is unavailable. Local tools remain available.','خدمة الذكاء الاصطناعي غير متاحة. الأدوات المحلية متاحة.'],evidence_rejected:['The response could not pass evidence checks. Please rephrase.','تعذر التحقق من الأدلة. أعد صياغة السؤال.']}
 if(errors[code])throw Error(t(...errors[code]))
 }
 if(!res.ok)throw Error(res.status===403?t('Session unavailable. Restart the local launcher.','الجلسة غير متاحة. أعد تشغيل التطبيق المحلي.'):res.status===429?t('A search is running. Try again shortly.','البحث قيد التنفيذ. حاول بعد قليل.'):t('Unable to complete this request. Check the inputs or local server.','تعذر إتمام الطلب. تحقق من المدخلات أو الخادم المحلي.'))
 return res.json()
}
function nav(k){
 return '<button data-view="'+k+'" class="'+(view===k?'active':'')+'">'+icon(k)+'<span>'+t(...names[k])+'</span>'+(k==='saved'&&saved.size?'<small>'+saved.size+'</small>':'')+'</button>'
}
function renderNav(){
 document.documentElement.dir=ar?'rtl':'ltr'
 document.documentElement.lang=ar?'ar':'en'
 $('aside').innerHTML='<div class="brand">'+brand+'<span>News Lab</span></div><div class="eyebrow">'+t('Workspace','مساحة العمل')+'</div><nav>'+['ask','archive','analytics','saved'].map(nav).join('')+'</nav><div class="bottom">'+nav('help')+'<div class="employee"><b>'+info.employee+'</b><div>'+t('Employee ','الموظف ')+info.employee+'<small>'+label(info.role)+'</small></div>'+icon('lock',16)+'</div></div>'
 $('header').innerHTML='<button id="menu" aria-label="Menu">'+icon('menu')+'</button><span class="crumb">'+t('Workspace','مساحة العمل')+icon('next',13)+'</span><strong>'+t(...names[view])+'</strong><span class="status"><i></i>'+(info.sol?t('Live AI · Sol','ذكاء مباشر · Sol'):info.unavailable?t('Sol unavailable · Local','Sol غير متاح · محلي'):t('Local mode','الوضع المحلي'))+'</span><button id="lang">'+icon('globe',16)+t('العربية','English')+'</button>'
}
function bookmark(row){
 const yes=saved.has(row.news_id)
 const title=yes?t('Remove bookmark','إزالة من المحفوظات'):t('Save article','حفظ الخبر')
 return '<button class="mark '+(yes?'marked':'')+'" data-save="'+row.news_id+'" title="'+title+'" aria-label="'+title+'" aria-pressed="'+yes+'">'+icon('saved',18,yes?'currentColor':'none')+'</button>'
}
function list(rows){
 return rows.map(r=>'<article><button class="story" data-id="'+r.news_id+'">'+thumb(r.category)+'<span class="storytext"><span class="meta">'+label(r.category)+' <em>·</em> '+date(r.date)+(r.status==='Published'?'':' <em>·</em> '+label(r.status))+'</span><b dir="auto">'+esc(r.title)+'</b></span><span class="format">'+esc(r.sources.map(s=>s.split('-')[0]).join(' + '))+'</span></button>'+bookmark(r)+'</article>').join('')||'<div class="empty">'+icon('archive',30)+t('No matching articles','لا توجد أخبار مطابقة')+'</div>'
}
async function detail(id){
 const r=await api('article',{id})
 dialog.innerHTML='<div class="row"><span class="eyebrow">'+t('Source record','سجل المصدر')+'</span><button id="close" aria-label="Close">'+icon('close')+'</button></div><div class="meta">'+label(r.category)+' · '+date(r.date)+' · '+label(r.status)+'</div><h2 dir="auto">'+esc(r.title)+'</h2><p dir="auto">'+esc(r.content)+'</p><div class="row refs"><div>'+r.sources.map(s=>'<code>'+esc(s)+'</code>').join(' ')+'</div>'+bookmark(r)+'</div>'
 dialog.showModal()
}
function result(answer){
 if(!answer)return ''
 return '<section class="panel result"><div class="row"><strong>'+icon(answer.supported?'check':'help')+(answer.engine==='demo'?t('Published source excerpts','مقتطفات المصادر المنشورة'):answer.clarify?t('Clarification needed','توضيح مطلوب'):t(answer.supported?'Verified answer':'Evidence unavailable',answer.supported?'إجابة موثّقة':'الأدلة غير كافية'))+'</strong></div><p dir="auto">'+esc(answer.answer).replace(/\[([A-Z]+-\d+)\]/g,(m,code)=>{
 const source=answer.items.find(r=>r.sources.includes(code))
 return source?'<button class="cite" data-id="'+source.news_id+'">'+m+'</button>':m
 })+'</p>'+(answer.execution?.agents?'<details><summary>'+t('Agent execution','تنفيذ الوكلاء')+'</summary>'+answer.execution.agents.map(a=>'<p>'+esc(a.role)+' · '+esc(a.model)+' · '+esc(a.stage)+' · '+esc(a.seconds)+' s</p>').join('')+'</details>':t('Local tools','أدوات محلية'))+(answer.audits||[]).map(audit).join('')+(answer.audit?audit(answer.audit):answer.items.length?'<div class="eyebrow">'+t('Supporting sources','المصادر الداعمة')+'</div>'+list(answer.items):'<button data-view="archive">'+t('Search by keyword','ابحث بالكلمات المفتاحية')+icon('arrow')+'</button>')+'</section>'
}
function audit(a){
 const last=new Date(a.end_date_exclusive+'T00:00:00Z');last.setUTCDate(last.getUTCDate()-1)
 return '<div class="meta">'+t('Published archive count','إحصاء الأرشيف المنشور')+' · '+label(a.status)+' · '+date(a.start_date)+' – '+date(last.toISOString().slice(0,10))+' · '+t('Excluded without a date','مستبعد بلا تاريخ')+' '+a.visible_records_with_unknown_date+'</div>'
}
function persistChat(){if(historyKey)sessionStorage.setItem(historyKey,JSON.stringify(messages.slice(-40)))}
function research(){
 const transcript=messages.map(m=>m.user?'<section class="message user"><small>'+t('You','أنت')+'</small><p dir="auto">'+esc(m.user)+'</p></section>':m.error?'<section class="panel message error" role="alert">'+esc(m.error)+'</section>':result(m.answer)).join('')
 const tips=promptList.map((x,i)=>'<button data-tip="'+i+'">'+t(...x)+'</button>').join('')
 return '<section class="chat"><div class="row chat-title"><div><span class="eyebrow">'+t('Research desk','مكتب البحث')+'</span><h1>'+t('Ask the archive','اسأل الأرشيف')+'</h1></div><button id="reset">'+t('Clear conversation','مسح المحادثة')+'</button></div><div class="conversation" role="log" aria-label="'+t('Conversation','المحادثة')+'">'+(transcript||'<div class="empty">'+t('Ask a question in English or Arabic. Answers include verified sources.','اسأل بالعربية أو الإنجليزية. تتضمن الإجابات المصادر الموثقة.')+'<div class="tips">'+tips+'</div></div>')+(busy?'<p role="status">'+t('Processing your request…','جارٍ معالجة طلبك…')+'</p>':'')+'</div><form id="ask" class="composer"><textarea name="q" dir="auto" required maxlength="500" '+(busy?'readonly':'')+' aria-label="'+t('Question','السؤال')+'" placeholder="'+t('Ask about the archive…','اسأل عن الأرشيف…')+'">'+esc(question)+'</textarea><div class="row"><small>'+t(info.sol?'Live AI available · approved synthetic data only':'Public demo · browser search and counts',info.sol?'الذكاء الاصطناعي متاح · بيانات تجريبية معتمدة فقط':'عرض عام · بحث وإحصاء داخل المتصفح')+'</small><button class="primary" '+(busy?'disabled':'')+'>'+t(busy?'Working…':'Send',busy?'جارٍ العمل…':'إرسال')+icon('send',17)+'</button>'+(info.sol?'<button type="submit" value="local">'+t('Local only','محلي فقط')+'</button>':'')+'</div></form></section>'
}
function options(obj,selected){
 return Object.keys(obj).filter(k=>k!=='-').map(k=>'<option value="'+esc(k)+'" '+(selected===k?'selected':'')+'>'+label(k)+'</option>').join('')
}
function browse(){
 return '<h1>'+t('Archive','الأرشيف')+'</h1><form id="filter"><label>'+icon('search',17)+'<input name="query" maxlength="200" placeholder="'+t('Title or keyword','عنوان أو كلمة')+'" value="'+esc(filters.query)+'"></label>'+['category','language','status'].map((k,i)=>'<select aria-label="'+k+'" name="'+k+'"><option value="">'+t(...[['All categories','كل الأقسام'],['Language','اللغة'],['Status','الحالة']][i])+'</option>'+options(info[k],filters[k])+'</select>').join('')+'<button class="primary">'+t('Search','بحث')+'</button></form><div id="stories"></div>'
}
function analytics(){
 const months=Object.entries(info.month).filter(([k])=>k!=='-').sort().slice(-12),max=Math.max(...months.map(x=>x[1]))
 return '<h1>'+t('Analytics','التحليلات')+'</h1><p>'+t('Counts reflect your access and the stored article date.','تعتمد الأرقام على صلاحياتك والتاريخ المخزّن للخبر.')+'</p><div class="stats">'+Object.entries({[t('All articles','كل الأخبار')]:info.total,...info.status}).map(([k,n])=>'<div class="panel">'+label(k)+'<h2>'+n+'</h2></div>').join('')+'</div><section class="panel chart"><h2>'+t('Articles by month','الأخبار حسب الشهر')+'</h2>'+months.map(([k,n])=>'<div class="bar"><bdi>'+k+'</bdi><div><i style="width:'+100*n/max+'%"></i></div>'+n+'</div>').join('')+'<small>'+t('Undated','بلا تاريخ')+' · '+(info.month['-']||0)+'</small></section><section class="panel"><h2>'+t('Count by date range','إحصاء حسب الفترة')+'</h2><form id="count"><label>'+t('From','من')+'<input type="date" name="start" required></label><label>'+t('Through','حتى')+'<input type="date" name="end" required></label><label>'+t('Status','الحالة')+'<select name="status">'+options(info.status,'Published')+'</select></label><button class="primary">'+t('Count','احسب')+'</button></form><div id="counted"></div></section>'
}
async function render(){
 const id=++epoch
 renderNav()
 document.body.classList.remove('open')
 if(view==='analytics'){main.innerHTML=analytics();return}
 if(view==='help'){
 main.innerHTML='<h1>'+t('User guide','دليل الاستخدام')+'</h1>'+[
 ['Research','Ask in English or Arabic. Name the subject and the unit or date you need. Select a citation to read the original text. Try a suggested question to get started.','البحث','اسأل بالعربية أو الإنجليزية وحدد موضوع الخبر والوحدة أو التاريخ. افتح المرجع لقراءة النص أو جرّب الأسئلة المقترحة.'],
 ['Archive & saved','Filter by keyword, category, language or status. Bookmarks last for this session. Documents are synthetic training data.','الأرشيف والمحفوظات','ابحث حسب الكلمة أو القسم أو اللغة أو الحالة. تُحفظ الإشارات خلال الجلسة فقط. الأخبار تدريبية افتراضية.'],
 ['Analytics','Choose a date range and a status to count visible articles. Both dates are included. Undated records are shown separately.','التحليلات','اختر فترة وحالة لإحصاء الأخبار المتاحة مع احتساب اليومين. تظهر الأخبار غير المؤرخة منفصلة.'],
 ['Access','Your local session is bound to one employee. Research answers use published evidence. Other authorized documents are available in the archive.','الصلاحيات','الجلسة مرتبطة بموظف واحد. تستند الإجابات إلى الأخبار المنشورة. بقية الوثائق المسموحة متاحة في الأرشيف.']
 ].map(x=>'<section class="panel"><h2>'+x[ar?2:0]+'</h2><p>'+x[ar?3:1]+'</p></section>').join('')
 return}
 if(view==='saved'){
 main.innerHTML='<h1>'+t(...names.saved)+'</h1><div id="stories"></div>'
 const rows=await Promise.all([...saved].map(id=>api('article',{id})))
 if(epoch===id)$('#stories').innerHTML=list(rows)
 return}
 main.innerHTML=view==='ask'?research():browse()
 if(view==='ask')return
 const data=await api('browse',view==='ask'?{status:'Published'}:{...filters,page})
 if(epoch!==id)return
 items=data.items
 $('#stories').innerHTML=view==='ask'?list(items.slice(0,5)):'<div class="row pager"><span>'+data.total+' '+t('articles','خبرًا')+'</span><div><button data-page="-1" '+(page?'':'disabled')+'>'+t('Previous','السابق')+'</button> '+(page+1)+' / '+Math.max(1,Math.ceil(data.total/12))+' <button data-page="1" '+((page+1)*12>=data.total?'disabled':'')+'>'+t('Next','التالي')+'</button></div></div>'+list(items)
}
document.addEventListener('click',async event=>{
 const b=event.target.closest('button')
 if(!b){if(!event.target.closest('aside'))document.body.classList.remove('open');return}
 const d=b.dataset
 try{
 if(b.id==='menu'){document.body.classList.toggle('open');return}
 if(b.id==='close'){dialog.close();return}
 if(d.id){await detail(d.id);return}
 if(d.tip!==undefined&&!busy){question=t(...promptList[d.tip]);answer=null;await render();$('textarea').focus();return}
 if(d.save){
 saved.has(d.save)?saved.delete(d.save):saved.add(d.save)
 document.querySelectorAll('[data-save="'+d.save+'"]').forEach(el=>el.outerHTML=bookmark({news_id:d.save}))
 renderNav()
 if(view==='saved')await render()
 return}
 if(d.view){if(d.view==='archive'){filters={};page=0}view=d.view;window.scrollTo(0,0)}
 else if(d.page){page+=Number(d.page);window.scrollTo(0,0)}
 else if(b.id==='lang'){ar=!ar;localStorage.lang=ar?'ar':'en'}
 else if(b.id==='reset'){answer=null;question='';messages=[];persistChat()}
 else return
 await render()
 }catch(e){notify(e.message)}
})
document.addEventListener('input',e=>{if(e.target.name==='q'){question=e.target.value}})
document.addEventListener('keydown',e=>{if(e.target.name==='q'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();e.target.form.requestSubmit(e.target.form.querySelector('.primary'))}})
document.addEventListener('submit',async e=>{
 e.preventDefault()
 const data=Object.fromEntries(new FormData(e.target))
 try{
 if(e.target.id==='filter'){filters=data;page=0;await render();return}
 if(e.target.id==='count'){
 const a=await api('count',data)
 if($('#counted'))$('#counted').innerHTML='<h2>'+a.count+' '+t('articles','خبرًا')+'</h2>'+audit(a)
 return}
 if(busy||!data.q.trim())return
 busy=true;question='';answer=null;messages.push({user:data.q});persistChat()
 try{
 await render()
 answer=await api('ask',{question:data.q,engine:info.sol&&e.submitter?.value!=='local'?'sol':'local'})
 messages.push({answer});persistChat()
 }catch(error){messages.push({error:error.message});persistChat()}
 finally{busy=false;if(info.sol)info=await api('overview');if(view==='ask'){await render();document.querySelector('textarea')?.focus()}}
 }catch(e){notify(e.message)}
})
;(async()=>{
 try{
 const token=location.hash.slice(1)
 if(token){history.replaceState(null,'','/');await api('open',token)}
 info=await api('overview')
 historyKey='news_chat_'+info.history_id
 try{messages=JSON.parse(sessionStorage.getItem(historyKey)||'[]')}catch{messages=[]}
 await render()
 }catch(e){main.textContent=e.message}
})()
