#!/usr/bin/env node
/** 专题机制看板截图（验收用） */
const BASE = process.env.BASE || 'https://opening.yan.pub';
const http = require('http'); const fs = require('fs');
const { spawn } = require('child_process');
function get(u){return new Promise((res,rej)=>{http.get(u,r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>res(d));}).on('error',rej);});}
(async()=>{
  const port=9455;
  const chrome=spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',[
    '--headless=new',`--remote-debugging-port=${port}`,'--no-sandbox','--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity','--window-size=1440,3000','--hide-scrollbars',
    '--user-data-dir=/tmp/_cdp_shot','about:blank'],{stdio:'ignore'});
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
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:3000,deviceScaleFactor:1,mobile:false});
  await send('Page.navigate',{url:`${BASE}/index.html`});
  await new Promise(r=>setTimeout(r,3500));
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:3000,deviceScaleFactor:1,mobile:false});
  await new Promise(r=>setTimeout(r,800));
  // 滚到看板
  const ev=await send('Runtime.evaluate',{expression:`(function(){var e=document.getElementById('topic-pipeline');if(e){e.scrollIntoView();return JSON.stringify({found:true,top:e.getBoundingClientRect().top+window.scrollY});}return JSON.stringify({found:false});})()`,returnByValue:true});
  console.log('scroll:',ev.result.value);
  await new Promise(r=>setTimeout(r,600));
  const shot=await send('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync('/tmp/_topic_pipeline.png',Buffer.from(shot.data,'base64'));
  console.log('saved /tmp/_topic_pipeline.png');
  // 抽取看板文本
  const t=await send('Runtime.evaluate',{expression:`(function(){var e=document.getElementById('topic-pipeline');return e?e.innerText:'NONE';})()`,returnByValue:true});
  console.log('--- 看板文本 ---\n'+(t.result.value||'').slice(0,3000));
  ws.close(); chrome.kill('SIGKILL');
})().catch(e=>{console.error('ERR',e.message);process.exit(1);});
