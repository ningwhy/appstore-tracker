#!/usr/bin/env node
/** 看板区域裁剪放大截图（验收用） */
const BASE = process.env.BASE || 'https://opening.yan.pub';
const http = require('http'); const fs = require('fs');
const { spawn } = require('child_process');
function get(u){return new Promise((res,rej)=>{http.get(u,r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>res(d));}).on('error',rej);});}
(async()=>{
  const port=9466;
  const chrome=spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',[
    '--headless=new',`--remote-debugging-port=${port}`,'--no-sandbox','--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity','--window-size=1440,1000','--hide-scrollbars',
    '--force-device-scale-factor=2','--user-data-dir=/tmp/_cdp_zoom','about:blank'],{stdio:'ignore'});
  await new Promise(r=>setTimeout(r,2500));
  const list=JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));
  const page=list.find(t=>t.type==='page');
  const WebSocket=require('ws');
  const ws=new WebSocket(page.webSocketDebuggerUrl,{perMessageDeflate:false,maxPayload:200*1024*1024});
  let id=0; const pend=new Map();
  const send=(m,p={})=>new Promise((res,rej)=>{const mid=++id;const t=setTimeout(()=>{pend.delete(mid);rej(new Error('timeout '+m));},30000);pend.set(mid,{res,rej,t});ws.send(JSON.stringify({id:mid,method:m,params:p}));});
  ws.on('message',raw=>{const m=JSON.parse(raw.toString());if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);clearTimeout(p.t);m.error?p.rej(new Error(JSON.stringify(m.error))):p.res(m.result);}});
  await new Promise(r=>ws.on('open',r));
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:2,mobile:false});
  await send('Page.navigate',{url:`${BASE}/index.html`});
  await new Promise(r=>setTimeout(r,3500));
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:2,mobile:false});
  await new Promise(r=>setTimeout(r,800));
  const ev=await send('Runtime.evaluate',{expression:`(function(){var e=document.getElementById('topic-pipeline');if(!e)return 'NONE';var r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.left+window.scrollX),y:Math.round(r.top+window.scrollY),w:Math.round(r.width),h:Math.round(r.height)});})()`,returnByValue:true});
  console.log('box:',ev.result.value);
  const b=JSON.parse(ev.result.value);
  const shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,
    clip:{x:b.x,y:b.y,width:b.w,height:Math.min(b.h,1400),scale:2}});
  fs.writeFileSync('/tmp/_topic_zoom.png',Buffer.from(shot.data,'base64'));
  console.log('saved /tmp/_topic_zoom.png');
  ws.close(); chrome.kill('SIGKILL');
})().catch(e=>{console.error('ERR',e.message);process.exit(1);});
