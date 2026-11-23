const WebSocket=require('ws');const {spawn}=require('child_process');const http=require('http');
const PORT=9359;const CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT=process.env.LOCAL_PORT||'80';
function getJSON(p){return new Promise((res,rej)=>{http.get({host:'127.0.0.1',port:PORT,path:p},(r)=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>{try{res(JSON.parse(d))}catch(e){rej(e)}})}).on('error',rej)})}
(async()=>{
const url=process.argv[2];
const ch=spawn(CHROME,['--headless=new','--disable-gpu','--no-sandbox','--disable-setuid-sandbox','--disable-features=RendererCodeIntegrity','--disable-dev-shm-usage','--no-proxy-server','--host-resolver-rules=MAP opening.yan.pub:'+LOCAL_PORT+' 127.0.0.1:'+LOCAL_PORT,'--remote-debugging-port='+PORT,'--user-data-dir='+(process.env.CHROME_PROFILE||'/tmp/pw'),'about:blank'],{stdio:'ignore'});
for(let i=0;i<40;i++){try{await getJSON('/json/version');break}catch(e){await new Promise(r=>setTimeout(r,500))}}
const t=(await getJSON('/json/list')).find(x=>x.type==='page');
const ws=new WebSocket(t.webSocketDebuggerUrl,{maxPayload:200*1024*1024});
await new Promise(r=>ws.on('open',r));
let id=0;const pend=new Map();
ws.on('message',m=>{const d=JSON.parse(m);if(d.id&&pend.has(d.id)){pend.get(d.id)(d);pend.delete(d.id)}});
function send(m,p){return new Promise(res=>{const i=++id;pend.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:p||{}}))})}
async function ev(e){const r=await send('Runtime.evaluate',{expression:e,returnByValue:true,awaitPromise:true});return r.result&&r.result.result?r.result.result.value:null}
await send('Page.enable');await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride',{width:1440,height:900});
await send('Page.navigate',{url});
for(let i=0;i<60;i++){await new Promise(r=>setTimeout(r,2000));const n=await ev("document.querySelectorAll('#tbody tr:not(.detail)').length");if(n&&n>100)break}
await new Promise(r=>setTimeout(r,2000));
const out=await ev(`(function(){
 var w=document.querySelector('.wrap'), p=document.querySelector('.panel');
 var wr=w?w.getBoundingClientRect():null, pr=p?p.getBoundingClientRect():null;
 var tbl=document.querySelector('#tbl');
 return {innerWidth: window.innerWidth, docClientW: document.documentElement.clientWidth,
   wrap: wr?{w:Math.round(wr.width),cls:w.className}:null,
   panel: pr?{w:Math.round(pr.width),cls:p.className}:null,
   panelParent: p&&p.parentElement?{tag:p.parentElement.tagName,cls:p.parentElement.className,w:Math.round(p.parentElement.getBoundingClientRect().width)}:null,
   tableW: tbl?Math.round(tbl.getBoundingClientRect().width):null,
   tableWrapParent: tbl&&tbl.parentElement?{tag:tbl.parentElement.tagName,cls:tbl.parentElement.className,w:Math.round(tbl.parentElement.getBoundingClientRect().width)}:null};
})()`);
console.log(JSON.stringify(out,null,2));ws.close();ch.kill();process.exit(0);
})().catch(e=>{console.error('ERR',e.message);process.exit(1)});
