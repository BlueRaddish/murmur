'use strict';
const el = id => document.getElementById(id);
const action=el('action'), leave=el('leave'), heading=document.querySelector('h1');
const token=location.hash.slice(1);
history.replaceState(null,'',location.pathname);
const idle=[6,14,28,45,23,12,33,56,31,18,8,16,7,4], levels=idle.map(()=>0);
const bars=idle.map((_,i)=>[-1,1].map(side=>{
  const line=document.createElementNS('http://www.w3.org/2000/svg','line');
  line.setAttribute('x1',side*(60+8*i));line.setAttribute('x2',side*(60+8*i));
  line.setAttribute('opacity',.90-.047*i);el('bars').appendChild(line);return line;
}));
function plot(data){
  data.forEach((h,i)=>bars[i].forEach(line=>{
    line.setAttribute('y1',-h/2);line.setAttribute('y2',h/2);
  }));
}
plot(idle);
let ws,ctx,current,source,node,mic,timer,watchdog,requestTimer,started,linked=false,finished=false;
function show(title,hint,label,live=false){
  clearTimeout(requestTimer);
  document.body.classList.toggle('live',live);
  heading.textContent=title;el('hint').textContent=hint;
  el('badge').textContent=live?'●  Live':linked?'●  Linked':'Mic off';
  action.disabled=!label;action.textContent=label || 'Please wait…';
  leave.disabled=!linked;
  if(!live){el('clock').textContent='';plot(idle)}
}
function ready(hint='Tap Record here or hold Ctrl + Win on your PC.'){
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
    let phase=0,sum=0,count=0,lastPlot=0;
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
      if(performance.now()-lastPlot>70){
        lastPlot=performance.now();
        levels.pop();levels.unshift(2+74*Math.min(1,Math.sqrt(12*Math.sqrt(energy/input.length))));
        plot(levels);
      }
    };
    source.connect(node);node.connect(ctx.destination);
    started=performance.now();command('started',{id});
    show('Recording','Keep this page open. Stop to transcribe on your PC.','Stop & transcribe',true);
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
  if(current){command('request_stop');action.textContent='Stopping…'}
  else{ctx.resume().catch(()=>{});command('request_start');action.textContent='Starting…'}
  requestTimer=setTimeout(()=>{if(linked && action.disabled)closeLink('Recording request timed out.')},7000);
};
el('art').onclick=()=>{if(linked)action.click()};
leave.onclick=()=>closeLink('Microphone off.');
window.addEventListener('pagehide',()=>closeLink('Page closed.'));
document.addEventListener('visibilitychange',()=>{if(document.hidden && current)closeLink('Recording cancelled when the page was hidden.')});
