const WebSocket=require('ws');const {spawn}=require('child_process');const http=require('http');const fs=require('fs');
const PORT=9821, CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PROFILE='/tmp/shoot_scroll_profile';
function getJSON(p){return new Promise((res,rej)=>{http.get({host:'127.0.0.1',port:PORT,path:p},r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>{try{res(JSON.parse(d))}catch(e){rej(e)}})}).on('error',rej)})}
(async()=>{
  const url=process.argv[2], out=process.argv[3], sel=process.argv[4]||'#grid';
  try{fs.rmSync(PROFILE,{recursive:true,force:true})}catch(e){}
  const ch=spawn(CHROME,['--headless=new','--disable-gpu','--no-sandbox','--disable-setuid-sandbox','--disable-features=RendererCodeIntegrity','--hide-scrollbars','--window-size=1440,1100','--remote-debugging-port='+PORT,'--user-data-dir='+PROFILE,'about:blank'],{stdio:'ignore'});
  for(let i=0;i<60;i++){try{await getJSON('/json/version');break}catch(e){}await new Promise(r=>setTimeout(r,500))}
  const list=await getJSON('/json/list');const t=list.find(x=>x.type==='page');
  const ws=new WebSocket(t.webSocketDebuggerUrl,{perMessageDeflate:false,maxPayload:256*1024*1024});
  await new Promise((r,j)=>{ws.on('open',r);ws.on('error',j)});
  let id=0;const pend=new Map();
  ws.on('message',raw=>{let d;try{d=JSON.parse(raw.toString())}catch(e){return}
    if(d.id&&pend.has(d.id)){const cb=pend.get(d.id);pend.delete(d.id);cb(d)}});
  const cmd=(m,p)=>new Promise(res=>{const i=++id;const to=setTimeout(()=>{pend.delete(i);res({__timeout:1})},30000);pend.set(i,d=>{clearTimeout(to);res(d)});ws.send(JSON.stringify({id:i,method:m,params:p}))});
  await cmd('Page.enable');await cmd('Runtime.enable');
  await cmd('Page.navigate',{url});await new Promise(r=>setTimeout(r,11000));
  await cmd('Runtime.evaluate',{expression:`(function(){var e=document.querySelector('${sel}');if(e)e.scrollIntoView({block:'start'});return 1})()`,returnByValue:true});
  await new Promise(r=>setTimeout(r,1200));
  const s=await cmd('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(out,Buffer.from(s.result.data,'base64'));
  console.log('saved',out,fs.statSync(out).size,'B');
  ws.close();ch.kill();try{fs.rmSync(PROFILE,{recursive:true,force:true})}catch(e){}
  process.exit(0);
})().catch(e=>{console.error('ERR',e.message);process.exit(1)});
