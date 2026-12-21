"""Opt-in real TLS, browser and PCM checks with a synthetic audio source only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import ssl
import sys
import tempfile
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from phone_input import Companion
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

def check(engine,folder,output):
    stream=BrowserStream(folder)
    phone=Companion()
    pcm=bytearray()
    errors=[]
    def open_link():
        try: phone.connect('127.0.0.1',lambda:stream)
        except Exception as exc: errors.append(str(exc))
    def activity(op):
        try:
            if op=='request_start':phone.begin(pcm.extend)
            else:phone.finish()
        except Exception as exc:errors.append(str(exc))
    phone.on_action=activity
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
          const ctx=window.testContext=new AudioContext();
          const tone=ctx.createOscillator(),dest=ctx.createMediaStreamDestination();
          const gain=ctx.createGain();
          for(let i=0;i<80;i++){
            const level=.003+.4*Math.pow(Math.sin(i*.43),8)*(.2+.8*Math.abs(Math.sin(i*1.3)));
            gain.gain.setValueAtTime(level,ctx.currentTime+i*.055);
          }
          tone.connect(gain);gain.connect(dest);tone.start();await ctx.resume();
          window.lastTrack=dest.stream.getAudioTracks()[0];return dest.stream;
        }});""")
        page.set_default_timeout(8500)
        page.goto(stream.url)
        assert not page.evaluate('location.hash')
        def screen(state):
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert page.evaluate("getComputedStyle(document.body).backgroundColor==='rgb(9, 13, 16)'")
            assert page.evaluate("Math.abs(document.querySelector('#art').getBoundingClientRect().bottom-innerHeight)<2")
            if output: page.screenshot(path=str(output/(engine.name+'-'+state+'.png')),full_page=True)
        screen('connect')
        page.locator('#action').click()
        if not page.evaluate('!!navigator.mediaDevices && !!window.AudioContext'):
            assert engine.name=='webkit' and sys.platform=='win32'
            page.get_by_text('Disconnected',exact=True).wait_for()
            assert not phone.connected and not errors
            screen('unsupported')
            print(json.dumps(dict(browser=engine.name,unsupported_audio=True,
                                  verified='layout and unavailable microphone feedback only')),flush=True)
            return
        page.get_by_text('Ready to record',exact=True).wait_for()
        assert phone.connected and page.evaluate('window.requestCount')==0
        page.evaluate('window.deny=true')
        page.locator('#action').click()
        page.get_by_text('Allow microphone access',exact=False).wait_for()
        assert phone.error and not pcm
        try:phone.finish()
        except RuntimeError:pass
        page.evaluate('window.deny=false')
        page.locator('#action').click()
        page.get_by_text('Recording',exact=True).wait_for()
        wait(lambda:len(pcm)>88500)
        assert any(pcm)
        bars=page.locator('#bars rect').evaluate_all(
            "nodes=>nodes.map(b=>[+b.getAttribute('y'),+b.getAttribute('height')])")
        assert len(bars)>40 and all(y>=0 and abs(y+h-102)<.001 for y,h in bars)
        assert max(h for y,h in bars)-min(h for y,h in bars)>20
        screen('live')
        page.locator('#action').click()
        wait(lambda:phone.session is None)
        assert page.evaluate("window.lastTrack.readyState==='ended'")
        page.emulate_media(color_scheme='dark',reduced_motion='reduce')
        page.set_viewport_size({'width':320,'height':568})
        screen('dark')
        phone.begin(pcm.extend)
        wait(lambda:phone.started.is_set())
        assert not phone.error
        assert page.locator('#leave').is_hidden()
        page.locator('#devices').tap()
        assert page.locator('#host').inner_text()=='127.0.0.1'
        assert page.locator('#warning').is_visible()
        screen('devices')
        page.keyboard.press('Escape')
        assert page.locator('#device').is_hidden() and phone.connected
        assert page.evaluate("document.activeElement.id==='devices'")
        page.locator('#devices').click()
        page.locator('#leave').click()
        wait(lambda:not phone.connected)
        assert page.evaluate("window.lastTrack.readyState==='ended'")
        assert not errors,errors
        print(json.dumps(dict(browser=engine.name,pcm_bytes=len(pcm),negative_auth=True,
                              microphone='synthetic',real_apple_device=False)),flush=True)
    finally:
        phone.close()
        browser.close()

if __name__=='__main__':
    output=Path(sys.argv[1]) if len(sys.argv)>1 else None
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        for engine in (p.chromium,p.webkit):
            check(engine,folder,output)
