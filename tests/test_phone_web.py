"""Opt-in real TLS, browser and PCM checks with a synthetic audio source only."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
import json
from pathlib import Path
import ssl
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from phone_input import Companion
from phone_library import reply, PAGE
from phone_web import BrowserStream

def wait(check):
    deadline=time.monotonic()+10
    while not check() and time.monotonic()<deadline:
        time.sleep(.05)
    assert check()

async def reject_invalid_invites(stream):
    # A server rejecting the upgrade closes immediately. Read its status and
    # EOF on one event loop, without a separate synchronous reader thread.
    tls=ssl.create_default_context(cadata=stream.public.read_bytes())
    link='wss://'+stream.authority+'/audio'
    try:
        async with connect(link,origin='https://invalid.example',ssl=tls,proxy=None):
            raise AssertionError('Foreign origin accepted')
    except InvalidStatus as exc:
        assert exc.response.status_code==404
    async with connect(link,origin=stream.origin,ssl=tls,proxy=None) as peer:
        await peer.send('incorrect')
        try:
            await asyncio.wait_for(peer.recv(),timeout=3)
        except ConnectionClosed as exc:
            assert exc.rcvd and exc.rcvd.code==1000
        else:raise AssertionError('Unauthenticated client accepted')

def check(engine,folder,output,light=False):
    name=engine.name+('-light' if light else '')
    stream=BrowserStream(folder)
    phone=Companion()
    defaults=dict(continuous_input=light,voice_enter_enabled=False,voice_enter_phrase='green radish')
    phone.listening_defaults=lambda:defaults
    enters=[]
    release_enter=threading.Event()
    live_enter=Future()
    def fake_enter():
        enters.append(phone.session)
        if phone.session is not None:return live_enter
        return release_enter.wait(3) and len(enters)!=2
    phone.on_enter=fake_enter
    pasted=[]
    samples=['I moved our meeting to Thursday.','The next train leaves at eight.',
             'Could you pick up some coffee on the way home?','Remember to send the notes after lunch.']
    records=[dict(t=1734800000+i*660,text=samples[i%4]) for i in range(2*PAGE+1)]
    records[-1].update(text='Please send me the updated project plan.\n'+'Detailed notes. '*3900,
                       draft={'prompts':['PRIVATE DRAFT']})
    history=SimpleNamespace(items=records,prune=lambda:None)
    def respond(action):
        wait(lambda:not phone.library.empty())
        def handle(request):
            assert request['action']==action
            assert 'text' not in request
            return reply(history,request,paste=lambda text:pasted.append(text) or True)
        phone.serve_library(handle)
    phone.set_palette('#fec987','#8db9fc',True)
    pcm=bytearray()
    errors=[]
    def open_link():
        try: phone.connect('127.0.0.1',lambda:stream,share_history=True)
        except Exception as exc: errors.append(str(exc))
    def activity(op,generation,token,continuous=False):
        try:
            if op=='request_start':phone.begin(pcm.extend,continuous=continuous)
            else:phone.finish()
        except Exception as exc:errors.append(str(exc))
    phone.on_request=activity
    threading.Thread(target=open_link,daemon=True).start()
    wait(lambda:stream.url or errors)
    assert not errors,errors
    # Playwright's sync API owns the main thread's event loop.
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(asyncio.run,reject_invalid_invites(stream)).result(timeout=20)
    assert not phone.connected and stream.peer is None
    browser=engine.launch()
    try:
        page=browser.new_page(viewport={'width':390,'height':844},ignore_https_errors=True,
                              color_scheme='light',has_touch=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        # Use the actual browser's audio graph, substituting only the input track.
        page.add_init_script("""window.requestCount=0;
        if(!navigator.mediaDevices || !window.AudioContext) return;
        Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async()=>{
          window.requestCount++;
          if(window.deny) throw new Error('denied');
          if(window.testContext) await window.testContext.close();
          const ctx=window.testContext=new AudioContext();
          const dest=ctx.createMediaStreamDestination();
          const gain=window.testGain=ctx.createGain();
          gain.gain.value=.16;
          window.tones=[220,310,440,610,900,1080,1530,2140,3550,5110].map((f,i)=>{
            const tone=ctx.createOscillator(),volume=ctx.createGain();
            tone.frequency.value=f;
            volume.gain.value=[1,.08,.36,.04,.7,.18,.014,.22,.06,.025][i];
            tone.connect(volume);volume.connect(gain);tone.start();return tone;
          });
          gain.connect(dest);await ctx.resume();
          window.lastTrack=dest.stream.getAudioTracks()[0];return dest.stream;
        }});""")
        page.set_default_timeout(8500)
        page.goto(stream.url)
        assert not page.evaluate('location.hash')
        theme=page.locator('#theme')
        assert theme.get_attribute('aria-label')=='Switch to light mode'
        if light:
            theme.tap()
            # Reload the invitation on the same origin before pairing.
            page.goto('about:blank')
            page.goto(stream.url)
            assert theme.get_attribute('aria-label')=='Switch to dark mode'
        def screen(state,bright=light):
            page.evaluate("Promise.allSettled(document.getAnimations().map(a=>a.finished))")
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert theme.get_attribute('aria-label')==('Switch to dark mode' if bright else 'Switch to light mode')
            assert page.evaluate("getComputedStyle(document.body).backgroundColor")==(
                'rgb(244, 247, 248)' if bright else 'rgb(9, 13, 16)')
            assert page.evaluate("getComputedStyle(document.documentElement).colorScheme")==('light' if bright else 'dark')
            assert page.locator('meta[name=theme-color]').get_attribute('content')==('#f4f7f8' if bright else '#090d10')
            assert page.locator('#moon' if bright else '#sun').is_visible()
            assert page.evaluate(r"""() => {
              const style=s=>getComputedStyle(document.querySelector(s));
              function luminance(css){
                const [red,green,blue,alpha=1]=css.match(/[\d.]+/g).map(Number);
                const canvas=style('body').backgroundColor.match(/\d+/g).map(Number);
                const [r,g,b]=[red,green,blue].map((n,i)=>(n*alpha+canvas[i]*(1-alpha))/255)
                  .map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
                return .2126*r+.7152*g+.0722*b+.05;
              }
              function readable(selector,background){
                const fg=luminance(style(selector).color);
                const bg=luminance(style(background).backgroundColor);
                return Math.max(fg/bg,bg/fg)>=4.5;
              }
              return readable('h1','body') && readable('#hint','body') &&
                     readable('#action','#action') && readable('#theme','#theme') &&
                     readable('#badge','#device');
            }"""),state
            assert page.evaluate("Math.abs(document.querySelector('#art').getBoundingClientRect().bottom-innerHeight)<2")
            assert page.evaluate("""() => {
              const rect=s=>document.querySelector(s).getBoundingClientRect();
              const status=rect('section'),action=rect('#action'),hint=rect('#hint');
              const center=(status.top+status.bottom)/2/innerHeight;
              const live=document.body.classList.contains('live');
              const mode=document.querySelector('#continuous');
              const continuous=mode.getAttribute('aria-checked')==='true';
              const haze=!document.querySelector('#haze').hidden;
              const devices=rect('#devices'),theme=rect('#theme');
              const enter=rect('#enter');
              const key=document.querySelector('#enter');
              const hidden=getComputedStyle(key).visibility==='hidden' && key.disabled &&
                           key.getAttribute('aria-hidden')==='true' && getComputedStyle(key).pointerEvents==='none';
              const sheet=rect('#library'),inside=document.querySelector('#library').open;
              const content=rect(document.querySelector('#detail').hidden?'#entries':'#detail');
              return center>.35 && center<.49 && status.top>rect('header').bottom &&
                     (inside ? (enter.width>=48 && enter.width===enter.height &&
                       enter.top>=content.bottom && enter.bottom<=sheet.bottom &&
                       sheet.right-enter.right<24 && enter.right<=sheet.right) :
                     !enter.width || (live && !continuous ? hidden && action.width===rect('#controls').width :
                      !hidden && enter.width>=48 && enter.width===enter.height &&
                       enter.left>action.right && Math.abs(enter.right+action.left-innerWidth)<1 &&
                       Math.abs(enter.top-action.top)<1)) &&
                     (mode.hidden || (rect('#continuous').height>=44 &&
                       rect('#continuous').top>=hint.bottom && rect('#continuous').bottom<=action.top)) &&
                     status.bottom<hint.top && Math.abs(status.left+status.right-innerWidth)<1 &&
                     (rect('#spotlight').width>0)===haze &&
                     !document.querySelector('.ring') && theme.width>=44 && devices.width>=44 &&
                     devices.right<theme.left && theme.right<=innerWidth && theme.top===devices.top &&
                     (!live || rect('#clock').bottom<=status.bottom) &&
                     (!action.width || (action.top>hint.bottom && action.top>.64*innerHeight &&
                                        action.bottom<rect('#art').top));
            }"""),state
            if output:
                page.screenshot(path=str(output/(name+'-'+state+'.png')),full_page=True)
        screen('connect')
        enter=page.get_by_role('button',name='Send Enter to PC')
        history_button=page.locator('#historyButton')
        mode=page.get_by_role('switch',name='Continuous input')
        assert mode.is_hidden()
        assert history_button.is_hidden()
        assert enter.is_hidden()
        if light:
            page.evaluate('''() => {
              localStorage.setItem('murmur.mic.continuous','off');
              localStorage.setItem('murmur.mic.voiceEnter',JSON.stringify({enabled:false,phrase:'send now'}));
            }''')
        page.locator('#action').click()
        if not page.evaluate('!!navigator.mediaDevices && !!window.AudioContext'):
            assert engine.name=='webkit' and sys.platform=='win32'
            page.get_by_text('Disconnected',exact=True).wait_for()
            assert not phone.connected and not errors
            screen('unsupported')
            print(json.dumps(dict(browser=name,unsupported_audio=True,
                                  verified='layout and unavailable microphone feedback only')),flush=True)
            return
        page.get_by_text('Ready to record',exact=True).wait_for()
        assert phone.connected and page.evaluate('window.requestCount')==0
        colors="['--crest','--base'].map(k=>document.body.style.getPropertyValue(k))"
        heights="Array.from(document.querySelectorAll('#bars rect'),b=>+b.getAttribute('height'))"
        rest=page.evaluate(heights)
        assert page.evaluate(colors)==['rgb(254,201,135)','rgb(141,185,252)']
        settings=page.get_by_role('button',name='Listening settings')
        settings.wait_for()
        expected=dict(defaults,continuous_input=False,voice_enter_phrase='send now' if light else 'green radish')
        assert phone.listening==expected
        assert mode.is_enabled() and mode.get_attribute('aria-checked')=='false'
        screen('ready')
        dialog=page.locator('#listening')
        phrase=page.locator('#phrase')
        voice=page.locator('#voiceEnter')
        apply=page.locator('#applyListening')
        settings.tap()
        assert dialog.is_visible() and phrase.input_value()==expected['voice_enter_phrase']
        assert voice.get_attribute('aria-checked')=='false'
        assert 'send a message' in page.locator('#voiceHelp').inner_text()
        screen('listening')
        page.set_viewport_size({'width':320,'height':568})
        page.locator('#continuousSetting').tap()
        voice.tap()
        assert dialog.evaluate('d=>d.scrollHeight<=d.clientHeight+1 && d.scrollWidth<=d.clientWidth')
        screen('listening-compact')
        for invalid in ['!!!', 'x'*81]:
            phrase.fill(invalid)
            apply.tap()
            assert phrase.get_attribute('aria-invalid')=='true' and phone.listening==expected
        phrase.fill('  send   it  ')
        apply.tap()
        dialog.wait_for(state='hidden')
        expected=dict(continuous_input=True,voice_enter_enabled=True,voice_enter_phrase='send it')
        assert phone.listening==expected and mode.get_attribute('aria-checked')=='true'
        assert page.evaluate("JSON.parse(localStorage.getItem('murmur.mic.voiceEnter')).enabled")
        assert 'Voice Enter is on' in page.locator('#hint').inner_text()
        mode.tap()
        wait(lambda:mode.get_attribute('aria-checked')=='false')
        assert phone.listening==dict(expected,continuous_input=False)
        settings.tap()
        assert phrase.input_value()=='send it' and voice.get_attribute('aria-checked')=='true'
        voice.tap()
        page.keyboard.press('Escape')
        assert phone.listening['voice_enter_enabled']
        settings.tap()
        voice.tap()
        apply.tap()
        dialog.wait_for(state='hidden')
        assert not phone.listening['voice_enter_enabled'] and not enters
        page.set_viewport_size({'width':390,'height':844})
        history_button.tap()
        respond('list')
        preview=page.locator('.summary').first
        preview.wait_for()
        # Short initial pages fill the open sheet automatically.
        respond('list')
        wait(lambda:page.locator('.summary').count()==2*PAGE)
        assert not page.locator('#library time,.read,#earlier').count()
        assert page.locator('#libraryStatus').inner_text()==''
        assert page.locator('#rows').evaluate("""rows=>[...rows.children].every(b=>{
            const css=getComputedStyle(b);
            return b.className==='summary' && !b.childElementCount &&
                   css.whiteSpace==='nowrap' && css.textOverflow==='ellipsis' &&
                   b.offsetHeight<=46;
        })""")
        assert preview.evaluate('e=>e.scrollWidth>e.clientWidth')
        screen('history')
        preview.dblclick()
        respond('detail')
        respond('detail')
        wait(lambda:page.locator('#detail').text_content()==records[-1]['text'])
        assert not pasted and 'PRIVATE DRAFT' not in page.content()
        assert page.locator('#detail').evaluate('e=>e.scrollHeight>e.clientHeight')
        screen('detail')
        page.locator('#historyBack').tap()
        page.locator('.summary').nth(1).press('ArrowRight')
        respond('detail')
        wait(lambda:page.locator('#detail').text_content()==records[-2]['text'])
        page.locator('#historyBack').tap()
        preview.tap()
        page.locator('#entries').evaluate('e=>e.scrollTop=120')
        page.wait_for_timeout(450)
        assert phone.library.empty() and not pasted
        page.locator('#entries').evaluate('e=>e.scrollTop=e.scrollHeight')
        respond('list')
        wait(lambda:page.locator('.summary').count()==2*PAGE+1)
        page.locator('.summary').last.tap()
        page.locator('#historyDone').tap()
        page.wait_for_timeout(450)
        assert phone.library.empty() and not pasted and 'Detailed notes.' not in page.content()
        page.set_viewport_size({'width':320,'height':568})
        screen('compact-ready')
        history_button.tap()
        respond('list')
        preview.wait_for()
        screen('compact-history')
        preview.tap()
        respond('paste')
        page.get_by_text('Pasted on your PC.',exact=True).wait_for()
        assert pasted==[records[-1]['text']] and not enters
        enter.tap()
        wait(lambda:len(enters)==1)
        assert enter.is_disabled()
        release_enter.set()
        wait(lambda:enter.get_attribute('data-result')=='ok')
        assert page.locator('#library').is_visible()
        # The second key is refused. No retries, and History stays open.
        enter.tap()
        wait(lambda:enter.get_attribute('data-result')=='error')
        assert enters==[None,None]
        preview.tap()
        enter.tap()
        assert enter.is_disabled() and len(enters)==2
        respond('paste')
        wait(lambda:len(enters)==3)
        wait(lambda:enter.is_enabled())
        assert pasted==[records[-1]['text']]*2
        # An expired row cannot cause a subsequent Enter.
        preview.tap()
        enter.tap()
        wait(lambda:not phone.library.empty())
        phone.serve_library(lambda req:dict(request=req['request'],action='paste',error='Expired'))
        wait(lambda:enter.is_enabled())
        assert len(enters)==3
        preview.tap()
        enter.tap()
        page.keyboard.press('Escape')
        respond('paste')
        page.wait_for_timeout(180)
        assert len(enters)==3 and pasted==[records[-1]['text']]*3
        enters.clear()
        release_enter.clear()
        page.set_viewport_size({'width':390,'height':844})
        bounds=[page.locator(k).bounding_box() for k in ('#action','#enter')]
        enter.tap()
        wait(lambda:len(enters)==1)
        assert enter.is_disabled()
        page.evaluate("document.querySelector('#enter').click()")
        release_enter.set()
        page.get_by_text('Enter sent',exact=True).wait_for()
        assert enters==[None] and not pcm
        screen('enter')
        enter.tap()
        page.get_by_text('Enter wasn’t sent.',exact=False).wait_for()
        assert enters==[None,None] and enter.is_enabled()
        screen('enter-failure')
        assert page.evaluate("""['#theme','#action','#enter'].every(id=>{
            const css=getComputedStyle(document.querySelector(id));
            return css.backgroundImage==='none' && css.boxShadow==='none';
        })""")
        page.evaluate('window.deny=true')
        page.locator('#action').click()
        page.get_by_text('Allow microphone access',exact=False).wait_for()
        assert phone.error and not pcm
        try:phone.finish()
        except RuntimeError:pass
        page.evaluate('window.deny=false')
        page.evaluate("""() => {
          const action=document.querySelector('#action'), enter=document.querySelector('#enter');
          window.motion=[];
          function observe(t){
            const a=action.getBoundingClientRect(),b=enter.getBoundingClientRect();
            const style=getComputedStyle(enter);
            motion.push({time:t,x:b.left,width:a.width,color:style.backgroundColor,
                icon:+getComputedStyle(document.querySelector('#returnIcon')).opacity,
                expanded:enter.parentElement.classList.contains('expanded'),
                disabled:enter.disabled,interactive:style.pointerEvents!=='none'});
            requestAnimationFrame(observe);
          }
          requestAnimationFrame(observe);
        }""")
        page.locator('#action').click()
        page.get_by_text('Recording',exact=True).wait_for()
        wait(lambda:len(pcm)>88500)
        assert any(pcm)
        phone.set_palette('#010101','#050509',False)
        page.locator('#haze').wait_for(state='hidden')
        assert page.evaluate("document.body.style.getPropertyValue('--haze').split(',').every(c=>+c>140)")
        screen('contrast')
        phone.set_palette('#ff958a','#9cb6ff',True)
        page.locator('#haze').wait_for(state='visible')
        assert page.evaluate(colors)==['rgb(255,149,138)','rgb(156,182,255)']
        bars=page.locator('#bars rect').evaluate_all(
            "nodes=>nodes.map(b=>[+b.getAttribute('y'),+b.getAttribute('height')])")
        assert len(bars)>40 and all(y>=0 and abs(y+h-102)<.001 for y,h in bars)
        assert max(h for y,h in bars)-min(h for y,h in bars)>20
        clock=page.locator('#clock')
        assert clock.is_visible() and clock.inner_text().startswith('00:')
        screen('live')
        assert history_button.is_disabled()
        assert enter.is_hidden()
        stop=page.locator('#action').bounding_box()
        assert stop==dict(bounds[0],width=bounds[1]['x']+bounds[1]['width']-bounds[0]['x'])
        assert page.locator('#enter').is_disabled()
        merging=page.evaluate("motion.filter(f=>f.expanded)")
        assert merging and all(f['disabled'] and not f['interactive'] for f in merging)
        assert any(bounds[0]['width']<f['width']<stop['width'] and
                   bounds[1]['x']-50<f['x']<bounds[1]['x']-1 and 0<f['icon']<1 for f in merging)
        assert len({f['color'] for f in merging})>3 and merging[-1]['icon']==0
        brightness="['spotlight','haze'].map(id=>+getComputedStyle(document.getElementById(id)).opacity)"
        voiced=page.evaluate(brightness)
        assert .70<voiced[0]<.87 and voiced[0]==voiced[1]
        page.set_viewport_size({'width':320,'height':568})
        screen('compact-live')
        session,received=phone.session,len(pcm)
        page.evaluate("window.originalTrack=lastTrack")
        theme.tap()
        screen('toggled-live',not light)
        wait(lambda:len(pcm)>received+5000)
        assert phone.session==session and page.evaluate("lastTrack===originalTrack && lastTrack.readyState==='live'")
        theme.tap()
        assert page.evaluate("lastTrack===originalTrack && lastTrack.readyState==='live'")
        page.set_viewport_size({'width':390,'height':844})
        # An isolated tone should move the peak without moving any bar horizontally.
        positions="Array.from(document.querySelectorAll('#bars rect'),b=>b.getAttribute('x'))"
        xs=page.evaluate(positions)
        page.evaluate("tones.slice(1).forEach(t=>t.stop())")
        wait(lambda:page.evaluate(heights+".slice(30).every(h=>h<7)"))
        low=page.evaluate(heights)
        page.evaluate("tones[0].frequency.value=2100")
        wait(lambda:page.evaluate(heights+".slice(0,30).every(h=>h<7)"))
        high=page.evaluate(heights)
        assert min(max(low),max(high))>40
        assert high.index(max(high))-low.index(max(low))>20
        assert page.evaluate(positions)==xs
        page.evaluate("testGain.gain.value=0")
        wait(lambda:page.evaluate(heights+".every(h=>h<6)"))
        screen('silence')
        quiet=page.evaluate(brightness)
        assert .669<quiet[0]<voiced[0]-.02 and quiet[0]==quiet[1]
        page.evaluate("testGain.gain.value=.42")
        peak_bar=high.index(max(high))
        wait(lambda:page.evaluate(heights+f"[{peak_bar}]>60"))
        # Sample rendered frames while the server sends real protocol messages.
        page.evaluate("""index => {
          window.samples=[];
          const bar=document.querySelectorAll('#bars rect')[index];
          const haze=document.querySelector('#haze');
          function sample(t){
            samples.push({time:t,h:+bar.getAttribute('height'),hidden:haze.hidden,
                          rgb:document.body.style.getPropertyValue('--haze').split(',').map(Number)});
            requestAnimationFrame(sample);
          }
          requestAnimationFrame(sample);
        }""",peak_bar)
        configured=['rgb(255,149,138)','rgb(156,182,255)']
        working=['rgb(156,182,255)','rgb(255,255,255)']
        def settled():
            return (page.evaluate(colors)==configured and page.evaluate(heights)==rest and
                    page.evaluate("document.querySelector('#art').style.opacity==='0.72'"))
        def take():
            phone.begin(pcm.extend)
            wait(lambda:phone.started.is_set())
            assert not phone.error
            wait(lambda:page.evaluate(heights+".slice(8,18).some(h=>h>40)"))
            page.evaluate('samples.length=0')
        def saw_mint():
            return page.evaluate("samples.some(f=>f.rgb[1]>218)")
        phone.send('state',state='busy')
        assert enter.is_hidden()
        page.evaluate("document.querySelector('#enter').click()")
        # The old Enter location must now stop capture, with no remote key.
        page.touchscreen.tap(bounds[1]['x']+bounds[1]['width']/2,bounds[1]['y']+bounds[1]['height']/2)
        wait(lambda:phone.session is None)
        assert page.evaluate("window.lastTrack.readyState==='ended'")
        page.locator('body.busy').wait_for()
        assert page.locator('#action').is_disabled()
        assert enter.is_disabled() and len(enters)==2
        assert history_button.is_disabled()
        wait(lambda:page.evaluate(colors)==working)
        screen('settling')
        wait(lambda:page.evaluate(heights)==rest)
        stop_samples=page.evaluate('samples')
        assert any(rest[peak_bar]+2<s['h']<58 for s in stop_samples)
        assert any(160<s['rgb'][0]<250 for s in stop_samples)
        assert not saw_mint()
        screen('busy')
        reverse=page.evaluate("motion.filter(f=>!f.expanded && f.time>"+str(merging[-1]['time'])+")")
        assert any(bounds[0]['width']<f['width']<stop['width'] and
                   f['x']<bounds[1]['x'] and 0<f['icon']<1 for f in reverse)
        if output:
            (output/(name+'-merge.json')).write_text(json.dumps(dict(inward=merging[:30],outward=reverse[:30])))
        page.evaluate('samples.length=0')
        phone.send('complete')
        phone.send('state',state='idle')
        page.get_by_text('Ready to record',exact=True).wait_for()
        wait(saw_mint)
        screen('success')
        wait(settled)
        assert enter.is_enabled()
        assert [page.locator(k).bounding_box() for k in ('#action','#enter')]==bounds
        frames=page.evaluate('samples')
        peak=max(range(len(frames)),key=lambda i:frames[i]['rgb'][1])
        assert any(155<s['rgb'][1]<210 for s in frames[peak:])
        assert frames[-1]['time']-frames[peak]['time']>=540
        screen('restored')
        if output:
            (output/(name+'-frames.json')).write_text(json.dumps(dict(stop=stop_samples,success=frames)))

        # Continuous capture keeps a separate Enter target. It never sends a
        # key automatically, replays a tap while pending, or closes the track.
        mode.focus()
        page.keyboard.press('Space')
        wait(lambda:mode.get_attribute('aria-checked')=='true')
        page.keyboard.press('Space')
        wait(lambda:mode.get_attribute('aria-checked')=='false')
        mode.tap()
        wait(lambda:mode.get_attribute('aria-checked')=='true')
        assert page.evaluate("localStorage.getItem('murmur.mic.continuous')==='on'")
        screen('continuous-ready')
        page.locator('#action').tap()
        page.get_by_text('Listening',exact=True).wait_for()
        wait(lambda:phone.started.is_set())
        wait(lambda:page.evaluate(heights+".some(h=>h>40)"))
        assert mode.is_disabled() and history_button.is_disabled() and settings.is_disabled()
        assert page.locator('#label').inner_text()=='Stop'
        assert [page.locator(k).bounding_box() for k in ('#action','#enter')]==bounds
        assert enter.is_enabled() and len(enters)==2
        session=phone.session
        page.evaluate("window.originalTrack=lastTrack")
        assert clock.is_hidden() and not clock.text_content()
        screen('continuous-live')
        enter.tap()
        wait(lambda:len(enters)==3)
        assert enters[-1]==session and session is not None
        assert enter.is_disabled() and page.locator('#action').is_enabled()
        page.evaluate("document.querySelector('#enter').click()")
        received=len(pcm)
        wait(lambda:len(pcm)>received+5000)
        phone.send('enter_result',ok=True,id='another-take')
        page.get_by_text('Finishing speech before Enter',exact=False).wait_for()
        assert enter.is_disabled()
        live_enter.set_result(True)
        page.get_by_text('Enter sent',exact=True).wait_for()
        assert enter.is_enabled() and len(enters)==3 and phone.session==session
        assert page.evaluate("lastTrack===originalTrack && lastTrack.readyState==='live'")
        page.set_viewport_size({'width':320,'height':568})
        page.locator('#enterFeedback').wait_for(state='hidden')
        screen('continuous-compact')
        # Simulate a long take and check that audio still flows past a timer tick.
        page.evaluate("started-=1805*1000")
        received=len(pcm)
        wait(lambda:len(pcm)>received+32000)
        assert clock.is_hidden() and not clock.text_content()
        assert enter.is_enabled() and phone.session==session and not phone.error
        page.locator('#action').tap()
        wait(lambda:phone.session is None)
        phone.send('complete')
        phone.send('state',state='idle')
        wait(settled)
        assert mode.is_enabled() and mode.get_attribute('aria-checked')=='true'
        assert page.evaluate("originalTrack.readyState==='ended'") and len(enters)==3
        page.set_viewport_size({'width':390,'height':844})
        mode.tap()
        wait(lambda:mode.get_attribute('aria-checked')=='false')
        assert not phone.listening['continuous_input']
        # PC start overrides the local preference only for this take.
        phone.begin(pcm.extend,continuous=True)
        page.get_by_text('Listening',exact=True).wait_for()
        assert mode.get_attribute('aria-checked')=='true' and enter.is_enabled()
        assert clock.is_hidden() and not clock.text_content()
        phone.finish()
        phone.send('complete')
        phone.send('state',state='idle')
        wait(lambda:mode.is_enabled() and mode.get_attribute('aria-checked')=='false')
        wait(settled)
        assert len(enters)==3
        page.evaluate('samples.length=0')

        # No success is inferred from an early idle. A later explicit completion
        # still counts, even with haze disabled. A restart cancels its fade.
        phone.set_palette('#ff958a','#9cb6ff',False)
        page.locator('#haze').wait_for(state='hidden')
        take()
        phone.send('state',state='busy')
        phone.finish()
        phone.send('state',state='idle')
        wait(settled)
        assert not saw_mint()
        phone.send('complete')
        wait(saw_mint)
        assert page.evaluate('samples.every(f=>f.hidden)')
        screen('no-haze')
        take()
        assert page.evaluate(colors)==configured
        phone.send('state',state='busy')
        phone.finish()
        phone.send('state',state='error',message='No speech found')
        phone.send('complete')
        page.get_by_text('No speech found',exact=True).wait_for()
        wait(settled)
        assert not saw_mint()
        phone.set_palette('#ff958a','#9cb6ff',True)
        page.locator('#haze').wait_for(state='visible')
        page.emulate_media(color_scheme='dark',reduced_motion='reduce')
        page.set_viewport_size({'width':320,'height':568})
        screen('dark')
        take()
        screen('reduced-live')
        assert enter.is_hidden() and page.evaluate('document.getAnimations().length===0')
        assert page.evaluate(brightness)==[.72,.72]
        phone.send('state',state='busy')
        phone.finish()
        page.locator('body.busy').wait_for()
        assert page.evaluate(heights)==rest and page.evaluate(colors)==working
        phone.send('complete')
        page.get_by_text('Transcribed on your PC',exact=False).wait_for()
        assert settled() and not saw_mint()
        take()
        assert page.locator('#leave').is_hidden()
        page.locator('#devices').tap()
        assert page.locator('#host').inner_text()=='127.0.0.1'
        assert page.locator('#warning').is_visible()
        screen('devices')
        assert page.locator('#device').evaluate("d=>getComputedStyle(d).backgroundColor")==(
            'rgb(255, 255, 255)' if light else 'rgb(21, 29, 33)')
        page.keyboard.press('Escape')
        assert page.locator('#device').is_hidden() and phone.connected
        assert page.evaluate("document.activeElement.id==='devices'")
        page.locator('#devices').click()
        page.locator('#leave').click()
        wait(lambda:not phone.connected)
        assert enter.is_hidden() and mode.is_hidden() and len(enters)==3
        assert history_button.is_hidden() and pasted==[records[-1]['text']]*3
        assert page.evaluate("window.lastTrack.readyState==='ended'")
        assert not errors,errors
        print(json.dumps(dict(browser=name,pcm_bytes=len(pcm),negative_auth=True,continuous_enter=True,
                              microphone='synthetic',real_apple_device=False,palette=True,
                              peak_bars=[low.index(max(low)),high.index(max(high))],silence=True,
                              stop_frames=len(stop_samples),success_frames=len(frames))),flush=True)
    finally:
        phone.close()
        browser.close()

if __name__=='__main__':
    output=Path(sys.argv[1]) if len(sys.argv)>1 else None
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        for engine in (p.chromium,p.webkit):
            for light in (False,True):
                check(engine,folder,output,light)
