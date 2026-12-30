const paths={
ask:'M3 4h18v13H9l-6 4z M7 9h10M7 13h6',
archive:'M3 4h18v4H3zM5 8v12h14V8M10 12h4',
analytics:'M4 4v16h17M9 15v-5m5 5V5m5 10v-3',
saved:'M6 3h12v18l-6-4-6 4z',
arrow:'M4 12h16m-6-6 6 6-6 6',
next:'m9 6 6 6-6 6',
close:'M5 5l14 14M19 5 5 19',
search:'M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0m-2 6 6 6',
send:'M5 19 19 5M5 5h14v14',
globe:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20',
lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
book:'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3q-1 0-1 2M12 17v.2',
check:'m4 12 5 5L20 6',menu:'M3 6h18M3 12h18M3 18h18',
spark:'M10 3q0 8 8 9-8 1-8 9-1-8-8-9 7-1 8-9M19 2v6m-3-3h6'
}
function icon(n,size=19,fill='none'){
return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="'+fill+'" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" class="'+n+'"><path d="'+paths[n]+'"/></svg>'
}
const brand='<svg width="36" height="38" viewBox="0 0 36 38"><path fill="#edba69" d="M2 10 31 1v8L2 18z"/><path fill="#f6eee1" d="M2 21 31 12v8L2 29zM2 32l19-6v7L2 38z"/></svg>'
// Orthographic globe, drawn locally from simplified continent outlines.
function globe(){
 const land=[
 [-17,15,-10,32,0,36,13,37,22,32,32,31,34,19,44,12,52,12,42,-2,40,-16,32,-27,20,-36,12,-28,10,-16,8,-3,3,5,-10,4],
 [-9,36,-10,44,0,48,8,54,21,55,30,61,18,61,10,56,5,60,20,71,38,68,41,62,52,69,83,73,120,71,148,64,142,49,126,40,120,28,109,20,103,9,101,2,96,18,87,22,78,7,73,9,68,24,57,25,48,31,56,22,50,17,43,12,34,32,28,37,26,42,20,37,16,43,13,45,17,39,12,39,6,44,2,41],
 [-9,50,-5,59,0,57,2,50],[46,-14,51,-12,49,-26,44,-23],[97,5,111,-6,119,-8,116,-10,103,-7],[108,7,119,5,115,-5,110,-5],
 [-52,60,-67,77,-45,84,-16,79,-24,69],[-80,9,-70,13,-54,8,-35,-7,-44,-23,-65,-52,-73,-38]
 ]
 function inside(poly,x,y){
 let hit=false
 for(let i=0,j=poly.length-2;i<poly.length;j=i,i+=2){
 if((poly[i+1]>y)!=(poly[j+1]>y)&&x<(poly[j]-poly[i])*(y-poly[i+1])/(poly[j+1]-poly[i+1])+poly[i])hit=!hit
 }return hit}
 const rad=Math.PI/180
 function point(lon,lat){
 let a=(lon-42)*rad,b=lat*rad,v=17*rad, x=Math.cos(b)*Math.sin(a),y=Math.sin(b)*Math.cos(v)-Math.cos(b)*Math.cos(a)*Math.sin(v)
 if(Math.cos(b)*Math.cos(a)*Math.cos(v)+Math.sin(b)*Math.sin(v)<0)return ''
 return (240+119*x).toFixed(1)+' '+(139-119*y).toFixed(1)
 }
 let grid='',dots=''
 for(let i=-180;i<180;i+=15)for(let axis=0;axis<2;axis++){
 let pen=false
 for(let j=-180;j<=180;j+=2){
 const p=axis?(Math.abs(i)<90?point(j,i):''):(Math.abs(j)<=90?point(i,j):'')
 if(p)grid+=(pen?'L':'M')+p
 pen=!!p
 }}
 for(let lat=-80;lat<85;lat+=1.9)for(let lon=-180;lon<180;lon+=1.9/Math.cos(lat*rad)){
 const p=point(lon,lat)
 if(p&&land.some(poly=>inside(poly,lon,lat)))dots+='M'+p+'h.1'
 }
 return '<svg class="earth" viewBox="0 0 465 286" fill="none" aria-hidden="true"><g stroke="#679887" stroke-width=".65"><circle cx="240" cy="139" r="119" fill="#e5eee4"/><path opacity=".53" d="'+grid+'"/><path stroke="#629884" stroke-width="2.4" stroke-linecap="round" d="'+dots+'"/><ellipse cx="240" cy="139" rx="190" ry="55" transform="rotate(-24 240 139)"/><ellipse cx="240" cy="139" rx="170" ry="81" stroke-dasharray="3 5" transform="rotate(25 240 139)"/><path stroke="#bd843a" stroke-width="1.2" d="M111 186Q198 -20 304 135Q340 175 406 97"/></g><g fill="#c78339" stroke="#fff8e7" stroke-width="2"><circle cx="304" cy="135" r="5"/><circle cx="111" cy="186" r="5"/><circle cx="406" cy="97" r="4"/></g><circle cx="304" cy="135" r="10" stroke="#c78339"/><circle cx="381" cy="52" r="4" fill="#316c5f"/></svg>'
}
const earth=globe()
function thumb(category){
 const art={
 Space:['#163e43','#e8bc72','<circle cx="67" cy="12" r="7"/><path d="M0 44Q24 35 48 52H0M19 15Q12 43 50 38Z"/><path fill="none" d="M33 38l-6 12m9-12 4 11M22 18l16-3 7 19M33 31l5-16M43 12q7 1 8 9m-7-15q11 0 14 14M9 8h2m48 24h2m9-7h2"/>'],
 Environment:['#c5d7bf','#256654','<path d="M39 54Q27 24 9 26q1 22 30 28M40 43Q41 9 70 6Q73 31 40 43M34 31Q12 22 20 3q17 7 14 28"/><path stroke="#c5d7bf" d="M41 41 64 14M33 30 24 11M35 50 16 31"/><path d="M39 55v-15"/>'],
 Health:['#f3d9c4','#ad513a','<circle cx="40" cy="28" r="20" fill="none"/><path d="M0 29h26l6-6 6 15 6-25 5 16h31" fill="none" stroke-width="2.3"/>'],
 Sports:['#cee2e2','#2e717c','<circle cx="51" cy="21" r="5"/><path d="M20 35 41 21 28 12l-8 6 8-10 19 12-11 15M2 36q9-6 18 0t18 0t18 0t21 0M2 43q9-6 18 0t18 0t18 0t21 0" fill="none" stroke-width="2"/>']
 }
 const [bg,ink,shape]=art[category]||['#eadfc6','#886b42','<path d="M12 46V11h43v35zM18 16h30v9H18zM18 31h30M18 36h30M18 41h21M55 21h12v25H55" fill="none" stroke-width="2"/>']
 return '<svg class="thumb" viewBox="0 0 80 56" style="background:'+bg+'" fill="'+ink+'" stroke="'+ink+'" stroke-width="1.2">'+shape+'</svg>'
}
