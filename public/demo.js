const records=fetch('/archive.json').then(r=>r.json())
const norm=s=>s.toLowerCase().normalize('NFKC').replace(/[أإآ]/g,'ا').replace(/[\u064b-\u065f]/g,'')
window.demoAPI=async(action,data={})=>{
 const rows=await records
 const counts=field=>Object.fromEntries([...new Set(rows.map(r=>r[field]||'-'))].map(k=>[k,rows.filter(r=>(r[field]||'-')===k).length]))
 if(action==='open')return {ok:true}
 if(action==='overview')return {history_id:'public-demo',employee:'DEMO',role:'Published archive',total:rows.length,sol:false,status:{Published:rows.length},category:counts('category'),language:counts('language'),month:rows.reduce((a,r)=>{const k=r.date?.slice(0,7)||'-';a[k]=(a[k]||0)+1;return a},{})}
 if(action==='article'){const row=rows.find(r=>r.news_id===data.id);if(!row)throw Error('Source unavailable');return row}
 if(action==='count'){
 if(data.status!=='Published')throw Error('Published synthetic data only / بيانات منشورة تجريبية فقط')
 const end=new Date(data.end+'T00:00:00Z');end.setUTCDate(end.getUTCDate()+1)
 if(!data.start||!data.end||data.start>data.end||!Number.isFinite(+end))throw Error('Invalid dates / تواريخ غير صالحة')
 return {count:rows.filter(r=>r.date&&r.date>=data.start&&r.date<=data.end).length,status:'Published',start_date:data.start,end_date_exclusive:end.toISOString().slice(0,10),visible_records_with_unknown_date:rows.filter(r=>!r.date).length}
 }
 if(action==='browse'){
 const found=rows.filter(r=>['status','category','language'].every(k=>!data[k]||r[k]===data[k])&&(!data.query||norm(r.title+' '+r.content).includes(norm(data.query)))).sort((a,b)=>(b.date||'').localeCompare(a.date||''))
 return {total:found.length,items:found.slice((data.page||0)*12,(data.page||0)*12+12)}
 }
 if(action==='ask'){
 const terms=norm(data.question).split(/\s+/).filter(s=>s.length>3&&!['what','where','which','many','were','about','please','report','articles'].includes(s))
 const found=rows.map(r=>({r,score:terms.filter(s=>norm(r.title).includes(s)).length})).filter(x=>x.score>0).sort((a,b)=>b.score-a.score).slice(0,3).map(x=>x.r)
 return {engine:'demo',supported:found.length>0,items:found,answer:found.length?found.map(r=>r.content+' ['+r.sources[0]+']').join('\n\n'):'No matching evidence / لا توجد أدلة مطابقة'}
 }
 throw Error('Unsupported operation')
}
document.addEventListener('DOMContentLoaded',()=>{
 const observer=new MutationObserver(()=>{
 const el=document.querySelector('header .status');if(el&&!el.dataset.demo){el.dataset.demo='true';el.textContent=document.documentElement.lang==='ar'?'عرض عام · مقتطفات وبحث محلي':'Public demo · source excerpts and local search'}
 })
 observer.observe(document.body,{subtree:true,childList:true})
})
