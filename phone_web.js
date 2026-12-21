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

// Accept the desktop's colors without allowing arbitrary remote CSS. Keep
// dark hues recognizable by mixing in only enough white to lift contrast.
const palette={record:'#8ee2b9',busy:'#7daffb',haze:true};
let busy=false;
function visibleRGB(hex){
  const rgb=hex.slice(1).match(/../g).map(v=>parseInt(v,16));
  const light=rgb.map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);
  const luminance=.2126*light[0]+.7152*light[1]+.0722*light[2];
  if(luminance>=.34)return rgb;
  const lift=(.34-luminance)/(1-luminance);
  return light.map(v=>Math.round(255*(1.055*(v+(1-v)*lift)**(1/2.4)-.055)));
}
function tint(update){
  for(const key of ['record','busy']){
    if(typeof update?.[key]==='string' && /^#[a-f\d]{6}$/i.test(update[key]))palette[key]=update[key];
  }
  if(typeof update?.haze==='boolean')palette.haze=update.haze;
  const working=busy && !current;
  const a=visibleRGB(working?palette.busy:palette.record);
  const b=working?[255,255,255]:visibleRGB(palette.busy);
  const style=document.body.style;
  style.setProperty('--accent','rgb('+a+')');
  style.setProperty('--crest','rgb('+a+')');
  style.setProperty('--base','rgb('+b+')');
  style.setProperty('--haze',a.join(','));
  style.setProperty('--bloom',b.join(','));
  document.body.classList.toggle('busy',working);
  el('haze').hidden=!palette.haze;
}

// Each bar keeps the same frequency band for the whole take. The idle
// silhouette is static and never mixed with live microphone measurements.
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
let analyser,animation;
function meter(id){
  analyser=ctx.createAnalyser();
  analyser.fftSize=2048;
  analyser.smoothingTimeConstant=0;
  source.connect(analyser);
  const spectrum=new Float32Array(analyser.frequencyBinCount);
  const hz=ctx.sampleRate/analyser.fftSize;
  const bands=bars.map((_,i)=>{
    const center=85*Math.pow(72,i/(bars.length-1));
    const width=Math.max(hz,center*.10);
    return [Math.max(1,Math.floor((center-width)/hz)),
            Math.min(spectrum.length-1,Math.ceil((center+width)/hz))];
  });
  let last=0;
  function draw(now){
    if(current!==id)return;
    animation=requestAnimationFrame(draw);
    const delta=now-last;
    if(delta<(reduceMotion.matches?220:16))return;
    last=now;
    analyser.getFloatFrequencyData(spectrum);
    let loudest=0;
    for(let i=0;i<bands.length;i++){
      const [lo,hi]=bands[i];
      let db=-80;
      for(let j=lo;j<=hi;j++)db=Math.max(db,spectrum[j]);
      const amplitude=Math.max(0,Math.min(1,(db+72)/60));
      const target=3+92*amplitude**1.5;
      const tau=target>levels[i]?24:155;
      const response=reduceMotion.matches?1:1-Math.exp(-delta/tau);
      levels[i]+=(target-levels[i])*response;
      loudest=Math.max(loudest,levels[i]);
    }
    el('haze').style.opacity=reduceMotion.matches ? .72 : .55+.45*loudest/95;
    plot(levels);
  }
  animation=requestAnimationFrame(draw);
}
function show(title,hint,text,live=false){
  clearTimeout(requestTimer);
  tint();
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
  busy=false;
  show('Ready to record',hint,'Record');
}
function transcribing(){
  show('Transcribing…','Your PC is turning speech into text.',null);
}
function release(){
  current=null;clearInterval(timer);
  cancelAnimationFrame(animation);
  if(analyser){analyser.disconnect();analyser=null}
  if(node){node.onaudioprocess=null;node.disconnect();node=null}
  if(source){source.disconnect();source=null}
  if(mic){mic.getTracks().forEach(track=>track.stop());mic=null}
  levels.fill(0);
}
function closeLink(reason){
  if(finished)return;
  if(sheet.open)sheet.close();
  finished=true;linked=false;busy=false;clearTimeout(watchdog);release();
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
  busy=false;current=id;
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
    let phase=0,sum=0,count=0;
    node.onaudioprocess=e=>{
      if(current!==id)return;
      const input=e.inputBuffer.getChannelData(0), packet=new Uint8Array(16+input.length*2);
      packet.set(uuid);
      const view=new DataView(packet.buffer);
      let pos=16;
      for(const v of input){
        sum+=v;count++;phase+=16000;
        if(phase>=ctx.sampleRate){
          view.setInt16(pos,Math.max(-32768,Math.min(32767,Math.round(32768*sum/count))),true);
          pos+=2;phase-=ctx.sampleRate;sum=0;count=0;
        }
      }
      if(pos>16)send(2,packet.subarray(0,pos));
    };
    source.connect(node);node.connect(ctx.destination);
    started=performance.now();command('started',{id});
    show('Recording','Keep this page open while you dictate.','Stop & transcribe',true);
    meter(id);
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
  if(m.palette)tint(m.palette);
  if(m.op==='state')busy=m.state==='busy';
  if(m.op==='ping')command('pong');
  else if(m.op==='hello_ack'){linked=true;ready()}
  else if(m.op==='start')start(m.id);
  else if(m.op==='stop' && current===m.id){
    release();command('ended',{id:m.id});
    if(busy)transcribing();else ready('Audio sent. Check Murmur on your PC.');
  }else if(m.op==='complete' && !current)ready('Transcribed on your PC. Tap Record to start again.');
  else if(m.op==='state' && !current){
    if(busy)transcribing();
    else if(m.state==='error')ready(m.message || 'Check Murmur on the PC.');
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
