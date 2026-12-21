'use strict';
const el = id => document.getElementById(id);
const action=el('action'), leave=el('leave'), heading=document.querySelector('h1');
const token=location.hash.slice(1);
history.replaceState(null,'',location.pathname);
const sheet=el('device'), label=el('label'), reduceMotion=matchMedia('(prefers-reduced-motion: reduce)');
el('host').textContent=location.hostname;
el('devices').onclick=()=>sheet.showModal();
el('done').onclick=()=>sheet.close();
sheet.onclick=e=>{
  if(e.target!==sheet)return;
  const r=sheet.getBoundingClientRect();
  if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom)sheet.close();
};

// Idle is a still illustration. During a take only measured levels scroll past the baseline.
const bars=Array.from({length:65},(_,i)=>{
  const bar=document.createElementNS('http://www.w3.org/2000/svg','rect');
  bar.setAttribute('x',i*6+1.35);
  bar.setAttribute('width',3.3);
  bar.setAttribute('rx',1.65);
  el('bars').appendChild(bar);
  return bar;
});
const levels=bars.map(()=>0);
const idle=bars.map((_,i)=>{
  const crest=(x,w)=>Math.exp(-(((i-x)/w)**2));
  const envelope=8+31*crest(12,6)+19*crest(26,3)+46*crest(43,7)+14*crest(57,5);
  return 3+envelope*(.5+.5*Math.sin(i*1.16+.85*Math.sin(i*.78))**2);
});
function plot(data){
  data.forEach((h,i)=>{
    bars[i].setAttribute('y',100-h);
    bars[i].setAttribute('height',h+2);
  });
}
plot(idle);
let ws,ctx,current,source,node,mic,timer,watchdog,requestTimer,started,linked=false,finished=false;
function show(title,hint,text,live=false){
  clearTimeout(requestTimer);
  document.body.classList.remove('invited');
  document.body.classList.toggle('linked',linked);
  document.body.classList.toggle('ready',linked && !current);
  document.body.classList.toggle('live',live);
  heading.textContent=title;el('hint').textContent=hint;
  el('badge').textContent=live?'Connected · Recording':linked?'Connected · Mic off':'Mic off';
  action.disabled=!text;label.textContent=text || 'Please wait…';
  leave.hidden=!linked;
  el('warning').hidden=!current;
  if(!live){
    el('clock').textContent='';
    el('haze').style.opacity='';
    plot(idle);
  }else{
    levels.fill(3);
    plot(levels);
    if(sheet.open)sheet.close();
  }
}
function ready(hint='Tap Record or hold Ctrl + Win on your PC.'){
  show('Ready to record',hint,'Record');
}
function release(){
  current=null;clearInterval(timer);
  if(node){node.onaudioprocess=null;node.disconnect();node=null}
  if(source){source.disconnect();source=null}
  if(mic){mic.getTracks().forEach(track=>track.stop());mic=null}
  levels.fill(0);
}
function closeLink(reason){
  if(finished)return;
  if(sheet.open)sheet.close();
  finished=true;linked=false;clearTimeout(watchdog);release();
  if(ws)ws.close();if(ctx)ctx.close().catch(()=>{});
  show('Disconnected',reason+' Start a new browser link in Murmur on your PC.',null);
  action.hidden=true;
}
const encode=new TextEncoder(),decode=new TextDecoder();
function send(kind,data){
  if(ws.readyState!==1 || ws.bufferedAmount>96000){closeLink('Connection interrupted.');return}
  const frame=new Uint8Array(5+data.length);
  new DataView(frame.buffer).setUint32(0,data.length+1);frame[4]=kind;
  frame.set(data,5);ws.send(frame);
}
function command(op,values={}){send(1,encode.encode(JSON.stringify({op,...values})))}
function failed(id,message){
  if(id!==current)return;
  release();command('error',{id,message});ready(message);
}
async function start(id){
  if(current || document.hidden){command('error',{id,message:'Open the microphone page first.'});return}
  current=id;
  show('Starting microphone','Allow microphone access if prompted.','Cancel');
  try{
    await ctx.resume();
    if(current!==id)return;
    const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1},video:false});
    if(current!==id){stream.getTracks().forEach(t=>t.stop());return}
    mic=stream;
    const track=mic.getAudioTracks()[0];
    track.onended=()=>failed(id,'Microphone disconnected. Check your input and try again.');
    track.onmute=()=>failed(id,'Microphone interrupted. Return here and try again.');
    source=ctx.createMediaStreamSource(mic);
    node=ctx.createScriptProcessor(1024,1,1);
    const uuid=Uint8Array.from(id.replaceAll('-','').match(/../g),x=>parseInt(x,16));
    let phase=0,sum=0,count=0,lastPlot=0,peak=0;
    node.onaudioprocess=e=>{
      if(current!==id)return;
      const input=e.inputBuffer.getChannelData(0), packet=new Uint8Array(16+input.length*2);
      packet.set(uuid);
      const view=new DataView(packet.buffer);
      let pos=16,energy=0;
      for(const v of input){
        sum+=v;count++;phase+=16000;energy+=v*v;
        if(phase>=ctx.sampleRate){
          view.setInt16(pos,Math.max(-32768,Math.min(32767,Math.round(32768*sum/count))),true);
          pos+=2;phase-=ctx.sampleRate;sum=0;count=0;
        }
      }
      if(pos>16)send(2,packet.subarray(0,pos));
      if(current!==id)return;
      peak=Math.max(peak,Math.sqrt(energy/input.length));
      const now=performance.now();
      if(now-lastPlot>=(reduceMotion.matches?240:38)){
        lastPlot=now;
        // A logarithmic scale keeps quiet speech legible without flattening normal peaks.
        const volume=Math.min(1,Math.log1p(peak*72)/Math.log(73));
        levels.shift();levels.push(3+92*volume);
        el('haze').style.opacity=.65+.35*volume;
        plot(levels);
        peak=0;
      }
    };
    source.connect(node);node.connect(ctx.destination);
    started=performance.now();command('started',{id});
    show('Recording','Keep this page open while you dictate.','Stop & transcribe',true);
    function update(){
      const seconds=Math.floor((performance.now()-started)/1000);
      if(seconds>=1800){failed(id,'30-minute recording limit reached.');return}
      el('clock').textContent=[Math.floor(seconds/60),seconds%60].map(v=>String(v).padStart(2,'0')).join(':');
    }
    update();timer=setInterval(update,500);
  }catch(e){failed(id,'Allow microphone access in browser settings and try again.')}
}
function listen(){
  clearTimeout(watchdog);watchdog=setTimeout(()=>closeLink('PC stopped responding.'),12000);
}
function receive(e){
  listen();
  const frame=new Uint8Array(e.data);
  if(frame[4]!==1 || new DataView(e.data).getUint32(0)!==frame.length-4)throw Error();
  const m=JSON.parse(decode.decode(frame.subarray(5)));
  if(m.op==='ping')command('pong');
  else if(m.op==='hello_ack'){linked=true;ready()}
  else if(m.op==='start')start(m.id);
  else if(m.op==='stop' && current===m.id){
    release();command('ended',{id:m.id});ready('Audio sent. Check Murmur on your PC.');
  }else if(m.op==='complete' && !current)ready('Transcribed on your PC. Tap Record to start again.');
  else if(m.op==='state' && !current){
    if(m.state==='error')ready(m.message || 'Check Murmur on the PC.');
    else if(m.state==='select_phone')ready('Finish connecting in the PC microphone panel.');
    else if(action.disabled && m.state==='idle')ready();
  }
}
function connect(){
  if(!token || !navigator.mediaDevices?.getUserMedia || !window.AudioContext){
    closeLink('Use a trusted HTTPS link in a browser with microphone access.');return;
  }
  show('Connecting…','Checking the secure link to your PC.',null);
  try{
    ctx=new AudioContext();ctx.resume().catch(()=>{});
    ws=new WebSocket('wss://'+location.host+'/audio');ws.binaryType='arraybuffer';
    listen();
    ws.onopen=()=>{ws.send(token);command('hello',{version:1,rate:16000,format:'s16le-mono'})};
    ws.onmessage=e=>{try{receive(e)}catch{closeLink('Unexpected PC response.')}};
    ws.onclose=()=>closeLink('The link closed or expired.');
  }catch{closeLink('Could not start audio.')}
}
action.onclick=()=>{
  if(!linked){connect();return}
  action.disabled=true;
  if(current){command('request_stop');label.textContent='Stopping…'}
  else{ctx.resume().catch(()=>{});command('request_start');label.textContent='Starting…'}
  requestTimer=setTimeout(()=>{if(linked && action.disabled)closeLink('Recording request timed out.')},7000);
};
leave.onclick=()=>closeLink('Microphone off.');
window.addEventListener('pagehide',()=>closeLink('Page closed.'));
document.addEventListener('visibilitychange',()=>{if(document.hidden && current)closeLink('Recording cancelled when the page was hidden.')});
