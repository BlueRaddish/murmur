'use strict';
const el = id => document.getElementById(id);
const action=el('action'), leave=el('leave'), heading=document.querySelector('h1');
const token=location.hash.slice(1);
history.replaceState(null,'',location.pathname);
const sheet=el('device'), label=el('label'), reduceMotion=matchMedia('(prefers-reduced-motion: reduce)');
const enter=el('enter'),mode=el('continuous'),modeKey='murmur.mic.continuous';
let canEnter=false,enterPending=false,enterTimer,enterSession;
let canContinuous=false,preferContinuous=false,continuousTake=false;
const listening=el('listening'),settingsButton=el('listeningButton'),form=el('listeningForm');
const phrase=el('phrase'),settingsError=el('settingsError'),voiceKey='murmur.mic.voiceEnter';
const continuousSwitch=el('continuousSetting'),voiceSwitch=el('voiceEnter');
let applied=null,pendingSettings=null,settingsTimer;
function stored(key){
  try{return localStorage.getItem(key)}catch{return null}
}
function validPhrase(value){
  return typeof value==='string' && [...value].length<=80 && /[\p{L}\p{N}]/u.test(value);
}
function validSettings(value){
  return typeof value?.continuous_input==='boolean' && typeof value.voice_enter_enabled==='boolean' &&
         validPhrase(value.voice_enter_phrase);
}
function syncSettings(settings,source){
  if(pendingSettings || current || busy || !pcIdle)return;
  pendingSettings=source;
  action.disabled=true;
  for(const field of form.elements)field.disabled=true;
  el('applyListening').textContent='Applying…';
  controls();
  settingsTimer=setTimeout(()=>closeLink('Could not confirm listening settings.'),8000);
  command('listening',{settings});
}
function initialSettings(defaults){
  const saved=stored(modeKey);
  preferContinuous=saved==='on';
  if(!canContinuous || !validSettings(defaults))return;
  const settings={...defaults};
  if(saved==='on' || saved==='off')settings.continuous_input=preferContinuous;
  try{
    const voice=JSON.parse(stored(voiceKey));
    if(typeof voice?.enabled==='boolean' && validPhrase(voice.phrase)){
      settings.voice_enter_enabled=voice.enabled;
      settings.voice_enter_phrase=voice.phrase;
    }
  }catch{}
  syncSettings(settings,'initial');
}
function confirmedSettings({ok,settings}){
  if(!pendingSettings)return;
  if(!validSettings(settings)){closeLink('Invalid listening settings.');return}
  clearTimeout(settingsTimer);
  const source=pendingSettings;
  pendingSettings=null;
  applied=settings;
  preferContinuous=settings.continuous_input;
  for(const field of form.elements)field.disabled=false;
  el('applyListening').textContent='Apply';
  if(ok===true){
    if(source!=='initial'){
      try{
        localStorage.setItem(modeKey,preferContinuous?'on':'off');
        if(source==='sheet')localStorage.setItem(voiceKey,JSON.stringify({
          enabled:settings.voice_enter_enabled,phrase:settings.voice_enter_phrase
        }));
      }catch{}
    }
  }
  if(!current && !busy)ready();
  if(ok===true && listening.open)listening.close();
  if(ok!==true){
    if(listening.open)settingsError.textContent='Your PC declined the change. Try again when idle.';
    else enterMessage('Settings unchanged. Check your PC.');
  }
}
mode.onclick=()=>{
  if(mode.disabled || mode.hidden || pendingSettings)return;
  if(applied){syncSettings({...applied,continuous_input:!preferContinuous},'quick');return}
  preferContinuous=!preferContinuous;
  try{localStorage.setItem(modeKey,preferContinuous?'on':'off')}catch{}
  ready();
};
settingsButton.onclick=()=>{
  if(!applied || settingsButton.disabled)return;
  continuousSwitch.setAttribute('aria-checked',String(preferContinuous));
  voiceSwitch.setAttribute('aria-checked',String(applied.voice_enter_enabled));
  phrase.value=applied.voice_enter_phrase;
  phrase.removeAttribute('aria-invalid');
  settingsError.textContent='';
  listening.showModal();
};
el('closeListening').onclick=()=>listening.close();
for(const control of [voiceSwitch,continuousSwitch]){
  control.onclick=()=>control.setAttribute('aria-checked',String(control.getAttribute('aria-checked')!=='true'));
}
form.onsubmit=e=>{
  e.preventDefault();
  const value=phrase.value.trim().replace(/\s+/g,' ');
  if(!validPhrase(value)){
    phrase.setAttribute('aria-invalid','true');
    settingsError.textContent='Use up to 80 characters, including a letter or number.';
    phrase.focus();
    return;
  }
  settingsError.textContent='';
  phrase.removeAttribute('aria-invalid');
  syncSettings({
    continuous_input:continuousSwitch.getAttribute('aria-checked')==='true',
    voice_enter_enabled:voiceSwitch.getAttribute('aria-checked')==='true',
    voice_enter_phrase:value
  },'sheet');
};
function controls(){
  mode.hidden=el('listeningBar').hidden=!linked || !canContinuous || pendingSettings==='initial';
  const locked=!!current || busy || !pcIdle;
  mode.disabled=locked || (action.disabled && pendingSettings!=='quick');
  mode.setAttribute('aria-disabled',String(locked || action.disabled));
  settingsButton.hidden=!applied;
  settingsButton.disabled=locked || action.disabled;
  settingsButton.classList.toggle('active',!!applied?.voice_enter_enabled);
  if(listening.open && (!linked || busy || current || !pcIdle))listening.close();
  mode.setAttribute('aria-checked',String(current?continuousTake:preferContinuous));
  const merged=!!current && !continuousTake;
  enter.hidden=!linked || !canEnter;
  enter.disabled=enter.hidden || merged || (!!current && !mic) || busy || enterPending ||
                 action.disabled || !!waiting?.enterUntil;
  enter.setAttribute('aria-hidden',String(enter.hidden || merged));
  el('controls').classList.toggle('paired',!enter.hidden);
  el('controls').classList.toggle('expanded',canEnter && merged);
  historyButton.hidden=!linked || !canBrowse;
  historyButton.disabled=historyButton.hidden || busy || !!current || action.disabled || !pcIdle;
  if(historyButton.disabled && library.open)closeHistory();
}
function enterMessage(message='',result=''){
  clearTimeout(enterTimer);
  el('hint').style.visibility=message?'hidden':'';
  el('enterFeedback').textContent=message;
  if(result)enter.dataset.result=result;else delete enter.dataset.result;
  if(library.open && result){
    libraryStatus.classList.toggle('quiet',result==='ok');
    libraryStatus.textContent=message;
  }
  if(message && !enterPending)enterTimer=setTimeout(()=>enterMessage(),result==='ok'?1050:2600);
}
enter.onkeydown=e=>{if(e.repeat)e.preventDefault()};
enter.onclick=()=>{
  if(enter.disabled || document.hidden)return;
  if(library.open){
    // A fast second tap on Enter commits the pending single-tap paste.
    if(tap)browse('paste',{id:tap.id});
    if(waiting?.action==='paste'){
      waiting.enterUntil=performance.now()+1500;
      controls();
      return;
    }
  }
  sendEnter();
};
function sendEnter(){
  if(enter.disabled || document.hidden)return;
  enterPending=true;enterSession=current;
  enterMessage(current?'Finishing speech before Enter…':'');
  controls();
  // A lost acknowledgement must never cause another keypress.
  enterTimer=setTimeout(()=>{
    enterPending=false;
    enterMessage('Enter unconfirmed. Check your PC.','error');
    controls();
  },current?18000:4500);
  command('request_enter',current?{id:current}:{});
}
const library=el('library'),historyButton=el('historyButton'),libraryStatus=el('libraryStatus');
const rows=el('rows'),entries=el('entries'),detail=el('detail'),back=el('historyBack');
let more=false,openedRow;
let canBrowse=false,canPaste=false,pcIdle=false,sequence=0,waiting,historyTimer,tap;
function cancelTap(){
  if(!tap)return;
  clearTimeout(tap.timer);
  tap.button.classList.remove('selected');
  tap=null;
}
function resetHistory(){
  cancelTap();clearTimeout(historyTimer);
  if(waiting?.enterUntil)enter.disabled=enterPending || !!current || busy || action.disabled;
  waiting=null;
  if(enter.parentElement===library)el('controls').append(enter);
  detail.replaceChildren();rows.replaceChildren();
  detail.hidden=back.hidden=true;
  more=false;openedRow=null;
  entries.hidden=false;
  libraryStatus.textContent='';
}
function closeHistory(){
  resetHistory();
  library.close();
}
function browse(action,fields={}){
  cancelTap();
  if(waiting?.action==='list' && action!=='list'){
    clearTimeout(historyTimer);waiting=null;
  }
  if(historyButton.disabled || document.hidden || !library.open || waiting)return;
  if(action==='paste' && !canPaste)return;
  const request=String(++sequence);
  waiting={request,action,...fields};
  libraryStatus.classList.remove('quiet');
  libraryStatus.textContent='';
  historyTimer=setTimeout(()=>{
    waiting=null;
    controls();
    libraryStatus.textContent='No response. Check your PC.';
  },8000);
  command('library',waiting);
}
function readEntry(id,button){
  if(waiting && waiting.action!=='list')return;
  cancelTap();
  openedRow=button;
  detail.hidden=back.hidden=false;
  entries.hidden=true;
  back.focus();
  browse('detail',{id,offset:0});
}
function addEntry(item){
  const summary=document.createElement('button');
  summary.className='summary';
  summary.textContent=item.text;
  summary.setAttribute('aria-label',(canPaste?'Paste on PC: ':'Read transcript: ')+item.text);
  summary.setAttribute('aria-keyshortcuts','ArrowRight');
  summary.setAttribute('aria-description','Right arrow opens the full transcript without pasting.');
  summary.onkeydown=e=>{
    if(e.key==='ArrowRight'){e.preventDefault();readEntry(item.id,summary)}
    else if(e.repeat)e.preventDefault();
  };
  summary.onclick=()=>{
    if(waiting && waiting.action!=='list')return;
    if(!canPaste || tap?.button===summary){readEntry(item.id,summary);return}
    cancelTap();
    summary.classList.add('selected');
    tap={id:item.id,button:summary,timer:setTimeout(()=>browse('paste',{id:item.id}),360)};
  };
  rows.append(summary);
}
function loadMore(){
  if(!more || waiting || tap || !library.open || entries.hidden)return;
  if(entries.scrollHeight-entries.clientHeight-entries.scrollTop<=64)
    browse('list',{offset:rows.childElementCount});
}
function historyReply(m){
  if(!library.open || !waiting || m.request!==waiting.request || m.action!==waiting.action)return;
  const sent=waiting;
  waiting=null;clearTimeout(historyTimer);
  controls();
  if(m.error){libraryStatus.textContent=m.error;return}
  if(m.action==='list'){
    for(const item of m.items)addEntry(item);
    more=m.more===true && m.items.length>0;
    if(!rows.childElementCount)libraryStatus.textContent='No saved transcripts on this PC.';
    requestAnimationFrame(loadMore);
  }else if(m.id!==sent.id){
    libraryStatus.textContent='This transcript changed. Reopen History.';
  }else if(m.action==='paste'){
    libraryStatus.classList.toggle('quiet',m.pasted===true);
    libraryStatus.textContent=m.pasted===true?'Pasted on your PC.':'Paste not confirmed. Check your PC.';
    if(m.pasted===true && sent.enterUntil && library.open && document.hasFocus()){
      if(performance.now()<=sent.enterUntil)sendEnter();
      else{
        libraryStatus.classList.remove('quiet');
        libraryStatus.textContent='Paste complete. Tap Enter again to send.';
      }
    }
    requestAnimationFrame(loadMore);
  }else{
    detail.append(document.createTextNode(m.text));
    if(Number.isSafeInteger(m.next) && m.next>sent.offset && m.text){
      browse('detail',{id:m.id,offset:m.next});
    }else{
      detail.focus();
    }
  }
}
historyButton.onclick=()=>{
  resetHistory();
  // Keep a single control and acknowledgement state across both screens.
  library.append(enter);
  library.showModal();browse('list',{offset:0});
};
back.onclick=()=>{
  clearTimeout(historyTimer);waiting=null;
  detail.replaceChildren();detail.hidden=back.hidden=true;entries.hidden=false;
  libraryStatus.textContent='';
  openedRow?.focus({preventScroll:true});
  requestAnimationFrame(loadMore);
};
el('historyDone').onclick=closeHistory;
library.oncancel=resetHistory;
library.onclick=e=>{
  if(e.target!==library)return;
  const r=library.getBoundingClientRect();
  if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom)closeHistory();
};
library.onpointerdown=e=>{
  if(enter.contains(e.target))return;
  if(tap?.button.contains(e.target))clearTimeout(tap.timer);
  else cancelTap();
};
entries.onscroll=()=>{cancelTap();loadMore()};
library.onpointercancel=cancelTap;
window.addEventListener('resize',loadMore);
window.addEventListener('blur',()=>{
  cancelTap();
  if(waiting?.enterUntil){delete waiting.enterUntil;controls()}
});
document.addEventListener('visibilitychange',()=>{if(document.hidden && library.open)closeHistory()});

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
let busy=false,awaitingResult=false;
const EXIT=650;
const looks={
  idle:{work:0,mint:0,opacity:.72,haze:.72},
  live:{work:0,mint:0,opacity:1,haze:.72},
  busy:{work:1,mint:0,opacity:1,haze:.83},
  success:{work:0,mint:1,opacity:1,haze:1}
};
let phase='idle',look={...looks.idle},fadeFrame,settleFrame;
const theme=el('theme'),themeKey='murmur.mic.theme';
let lightMode=false;
function applyTheme(light){
  lightMode=light;
  const name=light?'light':'dark';
  document.documentElement.dataset.theme=name;
  document.querySelector('meta[name=color-scheme]').content=name;
  document.querySelector('meta[name=theme-color]').content=light?'#f4f7f8':'#090d10';
  theme.title=light?'Switch to dark mode':'Switch to light mode';
  theme.setAttribute('aria-label',theme.title);
  tint();
}
theme.onclick=()=>{
  applyTheme(!lightMode);
  try{localStorage.setItem(themeKey,document.documentElement.dataset.theme)}catch{}
};
try{lightMode=localStorage.getItem(themeKey)==='light'}catch{}
applyTheme(lightMode);

function smoothstep(start,duration){
  const t=reduceMotion.matches?1:Math.min(1,(performance.now()-start)/duration);
  return t*t*(3-2*t);
}
// Interrupt a fade from its currently visible mix. In particular a fast
// decode can finish while the waveform is still changing to the busy tint.
function transition(next){
  if(next==='success' && reduceMotion.matches)next='idle';
  if(phase===next){tint();return}
  cancelAnimationFrame(fadeFrame);
  phase=next;
  const from={...look},to=looks[next],start=performance.now();
  const duration=next==='idle'?EXIT:next==='busy'?240:180;
  function paint(){
    const t=next==='live'?1:smoothstep(start,duration);
    for(const key in to)look[key]=from[key]+(to[key]-from[key])*t;
    tint();
    if(t<1)fadeFrame=requestAnimationFrame(paint);
    else if(next==='success')transition('idle');
  }
  paint();
}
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
  const record=visibleRGB(palette.record),work=visibleRGB(palette.busy);
  const mix=(base,active,mint)=>base.map((v,i)=>Math.round(v*(1-look.work-look.mint)+
      active[i]*look.work+mint[i]*look.mint));
  const a=mix(record,work,[142,226,185]);
  const b=mix(work,[255,255,255],[208,255,231]);
  const style=document.body.style;
  // A darker version of the same hue keeps white glyphs and light-mode
  // text readable even when the desktop sends an almost white palette.
  const ink=color=>color.map(c=>Math.round(c*.43));
  style.setProperty('--accent','rgb('+(lightMode?ink(a):a)+')');
  style.setProperty('--shadow-base','rgb('+ink(b)+')');
  style.setProperty('--crest','rgb('+a+')');
  style.setProperty('--base','rgb('+b+')');
  style.setProperty('--haze',a.join(','));
  style.setProperty('--bloom',b.join(','));
  document.body.classList.toggle('busy',phase==='busy');
  el('art').style.opacity=look.opacity;
  paintLight();
  el('haze').hidden=!palette.haze;
  el('spotlight').hidden=!palette.haze;
}
function paintLight(){
  el('haze').style.opacity=look.haze;
  el('spotlight').style.opacity=look.haze;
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
// Audio capture ends immediately. Only the last rendered bar heights survive
// while the shape returns to rest, independently of PC response timing.
function settle(){
  const from=levels.slice(),start=performance.now();
  function paint(){
    const t=smoothstep(start,EXIT);
    if(t===1){settleFrame=null;plot(idle);return}
    plot(idle.map((h,i)=>from[i]+(h-from[i])*t));
    settleFrame=requestAnimationFrame(paint);
  }
  paint();
}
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
  let last=performance.now();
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
    // The lighting follows speech more gently than the individual bars.
    const target=.67+.20*(loudest-3)/92;
    const tau=target>look.haze?180:350;
    look.haze=reduceMotion.matches ? .72 : look.haze+(target-look.haze)*(1-Math.exp(-delta/tau));
    paintLight();
    plot(levels);
  }
  animation=requestAnimationFrame(draw);
}
function show(title,hint,text,live=false,success=false){
  clearTimeout(requestTimer);
  transition(current?'live':busy?'busy':success?'success':'idle');
  document.body.classList.remove('invited');
  document.body.classList.toggle('linked',linked);
  document.body.classList.toggle('ready',linked && !current);
  document.body.classList.toggle('live',live);
  document.body.classList.toggle('timed',live && !continuousTake);
  el('clock').hidden=!live || continuousTake;
  heading.textContent=title;el('hint').textContent=hint;
  el('badge').textContent=live?'Connected · Recording':linked?'Connected · Mic off':'Mic off';
  action.disabled=!text || (!!pendingSettings && !current);label.textContent=text || 'Please wait…';
  if(!enterPending)enterMessage();
  controls();
  leave.hidden=!linked;
  el('warning').hidden=!current;
  if(!live){
    el('clock').textContent='';
    if(!settleFrame)plot(idle);
  }else{
    levels.fill(3);
    plot(levels);
    if(sheet.open)sheet.close();
  }
}
function ready(hint,success=false){
  const pauseHint=applied?.voice_enter_enabled?'Pause to paste. Voice Enter is on.':'Pause to paste on your PC.';
  hint??=canContinuous && preferContinuous?pauseHint:'Tap Record or hold Ctrl + Win on your PC.';
  busy=false;
  show('Ready to record',hint,'Record',false,success);
}
function transcribing(){
  show('Transcribing…','Your PC is turning speech into text.',null);
}
function release(){
  if(enterPending && enterSession===current){
    enterPending=false;
    enterMessage();
  }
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
  finished=true;linked=false;busy=false;awaitingResult=false;clearTimeout(watchdog);release();
  canEnter=false;enterPending=false;
  clearTimeout(settingsTimer);pendingSettings=applied=null;
  canBrowse=canPaste=pcIdle=false;
  cancelAnimationFrame(settleFrame);settleFrame=null;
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
async function start(id,continuous){
  if(current || document.hidden){command('error',{id,message:'Open the microphone page first.'});return}
  cancelAnimationFrame(settleFrame);settleFrame=null;
  awaitingResult=false;busy=false;current=id;
  // A PC-initiated take can differ from this browser's next-record preference.
  continuousTake=canContinuous && continuous===true;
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
    if(continuousTake)show('Listening',applied?.voice_enter_enabled?
      'Voice Enter is on. Keep this page open.':'Pause to paste. Keep this page open.','Stop',true);
    else show('Recording','Keep this page open while you dictate.','Stop & transcribe',true);
    meter(id);
    if(continuousTake)return;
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
  if(m.op==='state'){busy=m.state==='busy';pcIdle=m.state==='idle';controls()}
  if(m.op==='ping')command('pong');
  else if(m.op==='hello_ack'){
    linked=pcIdle=true;canEnter=m.enter===true;canContinuous=m.continuous===true;
    canBrowse=m.history===true;canPaste=m.paste===true;
    initialSettings(m.listening);
    ready();
  }
  else if(m.op==='listening_ack')confirmedSettings(m);
  else if(m.op==='library')historyReply(m);
  else if(m.op==='enter_result' && enterPending && (!m.id || m.id===enterSession)){
    enterPending=false;
    if(m.ok===true)enterMessage('Enter sent','ok');
    else enterMessage('Enter wasn’t sent. Check your PC.','error');
    controls();
  }
  else if(m.op==='start')start(m.id,m.continuous);
  else if(m.op==='stop' && current===m.id){
    awaitingResult=!!mic;
    if(awaitingResult)settle();
    release();command('ended',{id:m.id});
    if(busy)transcribing();else ready('Audio sent. Check Murmur on your PC.');
  }else if(m.op==='complete' && !current && awaitingResult){
    awaitingResult=false;
    ready('Transcribed on your PC. Tap Record to start again.',true);
  }else if(m.op==='state' && !current){
    if(m.state==='error'||m.state==='select_phone')awaitingResult=false;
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
    ws.onopen=()=>{ws.send(token);command('hello',{version:1,rate:16000,format:'s16le-mono',listening:true})};
    ws.onmessage=e=>{try{receive(e)}catch{closeLink('Unexpected PC response.')}};
    ws.onclose=()=>closeLink('The link closed or expired.');
  }catch{closeLink('Could not start audio.')}
}
action.onclick=()=>{
  if(!linked){connect();return}
  action.disabled=true;controls();
  if(current){command('request_stop');label.textContent='Stopping…'}
  else{
    ctx.resume().catch(()=>{});
    command('request_start',canContinuous?{continuous:preferContinuous}:{});
    label.textContent='Starting…';
  }
  requestTimer=setTimeout(()=>{if(linked && action.disabled)closeLink('Recording request timed out.')},7000);
};
leave.onclick=()=>closeLink('Microphone off.');
window.addEventListener('pagehide',()=>closeLink('Page closed.'));
document.addEventListener('visibilitychange',()=>{if(document.hidden && current)closeLink('Recording cancelled when the page was hidden.')});
