#!/usr/bin/env node
/** 专题页 JS 异常专项探针（第六轮收尾）—— 抓 exceptionThrown + console + 网络失败 */
const BASE = process.env.BASE || 'https://opening.yan.pub';
const http = require('http');
const { spawn } = require('child_process');
const PAGE = process.argv[2] || 'opportunity_2026-11-05_v9_photo_filter_metapreset.html';

function get(url){return new Promise((res,rej)=>{http.get(url,r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>res(d));}).on('error',rej);});}

async function session(port, fn){
  const list = JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));
  const page = list.find(t=>t.type==='page');
  const WebSocket = require('ws');
  return new Promise((resolve,reject)=>{
    const ws = new WebSocket(page.webSocketDebuggerUrl,{perMessageDeflate:false,maxPayload:200*1024*1024});
    let id=0; const pend=new Map(); const events=[];
    const send=(method,params={})=>new Promise((res,rej)=>{
      const mid=++id; const t=setTimeout(()=>{pend.delete(mid);rej(new Error('timeout '+method));},20000);
      pend.set(mid,{res,rej,t});
      ws.send(JSON.stringify({id:mid,method,params}));
    });
    ws.on('message',raw=>{
      const m=JSON.parse(raw.toString());
      if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);clearTimeout(p.t);m.error?p.rej(new Error(JSON.stringify(m.error))):p.res(m.result);return;}
      if(m.method) events.push(m);
    });
    ws.on('error',e=>reject(e));
    ws.on('open',async()=>{
      try{
        await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable'); await send('Network.enable');
        await send('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false});
        await send('Page.navigate',{url:`${BASE}/${PAGE}`});
        await new Promise(r=>setTimeout(r,6000));
        await send('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false});
        await new Promise(r=>setTimeout(r,1200));
        const out = await fn(events, send);
        ws.close(); resolve(out);
      }catch(e){ ws.close(); reject(e); }
    });
  });
}

(async()=>{
  const port = 9444;
  const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',[
    '--headless=new',`--remote-debugging-port=${port}`,'--no-sandbox','--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity','--window-size=1440,900',
    '--user-data-dir=/tmp/_cdp_topic_exc','about:blank'],{stdio:'ignore'});
  await new Promise(r=>setTimeout(r,2500));
  try{
    await session(port, async (events, send)=>{
      console.log('=== exceptionThrown ===');
      events.filter(e=>e.method==='Runtime.exceptionThrown').forEach(e=>{
        const d=e.params.exceptionDetails;
        console.log(' *', d.text, '|', d.exception&&d.exception.description ? String(d.exception.description).slice(0,400) : '');
        if(d.stackTrace&&d.stackTrace.callFrames) d.stackTrace.callFrames.slice(0,5).forEach(f=>console.log('    at',f.functionName||'(anon)',f.url,':',f.lineNumber));
      });
      console.log('=== console ===');
      events.filter(e=>e.method==='Runtime.consoleAPICalled').slice(0,20).forEach(e=>{
        console.log(' ', e.params.type, e.params.args.map(a=>a.value!==undefined?a.value:(a.description||'')).join(' ').slice(0,300));
      });
      console.log('=== network failures ===');
      events.filter(e=>e.method==='Network.loadingFailed').forEach(e=>console.log('  FAIL', e.params.errorText, e.params.type));
      console.log('=== json responses ===');
      events.filter(e=>e.method==='Network.responseReceived').forEach(e=>{
        const u=e.params.response.url; if(u.includes('topic_tracking')||u.includes('topic_candidates')) console.log('  ', e.params.response.status, u);
      });
      const ev = await send('Runtime.evaluate',{expression:`JSON.stringify({
        body:(document.getElementById('tk-track-body')||{}).textContent||'NOBODY',
        scripts:document.querySelectorAll('script').length,
        inlineTk:[...document.querySelectorAll('script')].filter(s=>s.textContent.includes('tk-track-body')).length,
        readyState:document.readyState
      })`,returnByValue:true});
      console.log('=== eval ===', ev.result.value);
    });
  }catch(e){ console.error('ERR', e.message); }
  chrome.kill('SIGKILL');
})();
