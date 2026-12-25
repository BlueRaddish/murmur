"""Phone session state and recorder, independent of the Bluetooth implementation."""
from concurrent.futures import Future
import queue
import threading
import time
import uuid
from continuous_input import DEFAULT_PHRASE
from phone_protocol import CONTROL,PCM,RATE,VERSION,Writer,control,read_frame

def listening_settings(cfg, *, desktop=False):
    """Copy only listening preferences. Never pass a desktop config to the wire."""
    if not isinstance(cfg, dict):
        return None
    if not desktop and cfg.keys() != {'continuous_input', 'voice_enter_enabled', 'voice_enter_phrase'}:
        return None
    continuous = cfg.get('continuous_input', False)
    enabled = cfg.get('voice_enter_enabled', False)
    phrase = cfg.get('voice_enter_phrase', DEFAULT_PHRASE)
    if not desktop and (type(continuous) is not bool or type(enabled) is not bool):
        return None
    phrase = ' '.join(phrase.split()) if isinstance(phrase, str) else ''
    if len(phrase) > 80 or not any(c.isalnum() for c in phrase):
        if not desktop:
            return None
        enabled, phrase = False, DEFAULT_PHRASE
    return dict(continuous_input=continuous is True, voice_enter_enabled=enabled is True,
                voice_enter_phrase=phrase)


class Companion:
    def __init__(self):
        self.lock = threading.RLock()
        self.stream = self.writer = None
        self.status = 'Choose your paired Android phone'
        self.connected = False
        self.generation = 0
        self.session = None
        self.error = None
        self.started,self.ended = threading.Event(),threading.Event()
        self.start_sent = threading.Event()
        self.on_audio = lambda data: None
        self.on_enter = None
        self.on_action = lambda action: None
        self.on_request = None  # desktop routes control with the socket and take frozen at receipt
        self.on_lost = lambda: None
        self.on_ready = lambda token: None
        self.on_status = lambda: None
        self.lab = self.share_history = False
        self.library = queue.Queue(maxsize=3)
        self.palette = None
        self.device_name = 'Phone'
        self.listening_defaults = dict
        self.listening = None
        self.sync_listening = False

    def set_palette(self,record,busy,haze):
        """Refresh connected clients without adding any new protocol commands."""
        palette = dict(record=record,busy=busy,haze=bool(haze))
        if self.palette != palette:
            self.palette = palette
            self.notify('ping')

    def _status(self,text):
        self.status = text
        self.on_status()

    def connect(self,address,stream_factory=None,cancelled=None,lab=False,share_history=False):
        from phone_bluetooth import BluetoothStream
        with self.lock:
            if cancelled and cancelled():
                raise EOFError('Connection cancelled')
            self.close()
            generation = self.generation
            stream = self.stream = stream_factory() if stream_factory else BluetoothStream(lab=lab)
        self._status('Connecting to phone…')
        try:
            try:
                stream.connect(address)
            except OSError as exc:
                # Newly advertised RFCOMM services can time out on first discovery.
                if stream_factory is not None or exc.errno != 10060:
                    raise
                with self.lock:
                    if generation != self.generation:
                        raise EOFError('Connection cancelled')
                    stream.close()
                    stream = self.stream = BluetoothStream(lab=lab)
                    self._status('Bluetooth timed out. Retrying once…')
                stream.connect(address)
            kind,payload = read_frame(stream)
            hello = control(payload) if kind == CONTROL else {}
            if hello.get('lab',False) is not lab:
                raise ValueError('Use Connect Lab only with Murmur Lab.')
            if hello.get('op') != 'hello' or hello.get('version') != VERSION or hello.get('rate') != RATE or hello.get('format') != 's16le-mono':
                raise ValueError('Incompatible Murmur Mic version or audio format')
            with self.lock:
                if generation != self.generation:
                    raise EOFError('Connection cancelled')
                self.writer = Writer(stream)
                self.share_history = lab or share_history
                self.sync_listening = hello.get('listening') is True
                defaults = listening_settings(self.listening_defaults(), desktop=True) if self.sync_listening else None
                self.writer.command('hello_ack',version=VERSION,enter=self.on_enter is not None,continuous=True,
                                    history=self.share_history,paste=self.share_history,
                                    **({'listening': defaults} if defaults else {}),
                                    **({'palette':self.palette} if self.palette else {}))
                self.lab = lab
                self.connected = True
            self._status('Phone connected · microphone off')
            threading.Thread(target=self._read,args=(stream,generation),daemon=True).start()
            threading.Thread(target=self._heartbeat,args=(generation,),daemon=True).start()
        except Exception as exc:
            self._lost(generation,str(exc))
            raise

    def send(self,op,**fields):
        with self.lock:
            if not self.connected or self.writer is None:
                raise EOFError('Phone is not connected')
            writer = self.writer
        if op in ('ping','state','start') and self.palette:
            fields['palette'] = self.palette
        writer.command(op,**fields)

    def notify(self,op,**fields):
        if not self.connected:
            return
        generation = self.generation
        def work():
            try:
                if generation == self.generation:
                    self.send(op,**fields)
            except Exception as exc:
                self._lost(generation,str(exc))
        threading.Thread(target=work,daemon=True).start()

    def _read(self,stream,generation):
        try:
            while generation == self.generation:
                kind,payload = read_frame(stream)
                if generation != self.generation:
                    return
                if kind == PCM:
                    if len(payload) < 18 or (len(payload)-16)%2:
                        raise ValueError('Malformed phone audio frame')
                    with self.lock:
                        if self.session is not None and payload[:16] == self.session.bytes and not self.ended.is_set():
                            self.on_audio(payload[16:])
                    continue
                msg = control(payload)
                op = msg['op']
                if op in ('started','ended','error'):
                    with self.lock:
                        if self.session is None or msg.get('id') != str(self.session):
                            continue
                        if op == 'started':
                            self.started.set()
                            self._status('Recording phone microphone')
                            threading.Thread(target=self.on_ready,args=(msg['id'],),daemon=True).start()
                        elif op == 'ended':
                            self.ended.set()
                            self._status('Phone connected · microphone off')
                        else:
                            self.error = str(msg.get('message','Phone microphone failed'))[:300]
                            self._status('Phone microphone error: '+self.error)
                            self.started.set()
                            self.ended.set()
                            threading.Thread(target=self.on_lost,daemon=True).start()
                elif op == 'listening' and self.sync_listening:
                    with self.lock:
                        if generation != self.generation or not self.connected:
                            return
                        settings = listening_settings(msg.get('settings'))
                        ok = settings is not None and self.session is None
                        if ok:
                            self.listening = settings
                        current = self.listening or listening_settings(self.listening_defaults(), desktop=True)
                        writer = self.writer
                    writer.command('listening_ack', ok=ok, settings=current)
                elif op == 'request_enter' and self.on_enter is not None:
                    # Never queue a key for a later connection or a different take.
                    with self.lock:
                        if generation != self.generation or not self.connected:
                            return
                        writer = self.writer
                        token = msg.get('id')
                        try:
                            result = (self.on_enter() if token is None or (self.session and token == str(self.session))
                                      else False)
                        except Exception:
                            result = False
                    # A live Enter may wait for outstanding text. Keep draining PCM
                    # and Stop on this same reader while the decoder finishes.
                    args = (writer, generation, token, result)
                    if isinstance(result, Future):
                        threading.Thread(target=self._answer_enter,args=args,daemon=True).start()
                    else:
                        self._answer_enter(*args)
                elif op == 'library' and self.share_history:
                    self.library.put_nowait((generation,msg))
                elif op in ('request_start','request_stop'):
                    if self.on_request is not None:
                        args = (op,generation,self.session)
                        if op == 'request_start' and 'continuous' in msg:
                            args += (msg['continuous'] is True,)
                        threading.Thread(target=self.on_request,args=args,daemon=True).start()
                    else:
                        threading.Thread(target=self.on_action,args=(op,),daemon=True).start()
                elif op != 'pong':
                    raise ValueError('Unknown phone command')
        except Exception as exc:
            self._lost(generation,str(exc))

    def _answer_enter(self,writer,generation,token,result):
        if isinstance(result, Future):
            try:
                result = result.result(timeout=16)
            except Exception:
                result = False
        try:
            if generation == self.generation:
                writer.command('enter_result',ok=bool(result),**({'id':token} if token else {}))
        except Exception as exc:
            self._lost(generation,str(exc))

    def serve_library(self,handler):
        # The UI owns History. Only the wire write is dispatched to a worker.
        try:
            generation,request = self.library.get_nowait()
        except queue.Empty:
            return
        with self.lock:
            if not self.share_history or not self.connected or generation != self.generation:
                return
            writer = self.writer
            # Keep side effects bound to the generation that requested them.
            response = handler(request)
        def deliver():
            try:
                # Never send a delayed reply on a replacement connection.
                if self.generation == generation:
                    writer.command('library',**response)
            except Exception as exc:
                self._lost(generation,str(exc))
        threading.Thread(target=deliver,daemon=True).start()

    def _heartbeat(self,generation):
        while generation == self.generation:
            time.sleep(3)
            if generation != self.generation:
                return
            try:
                self.send('ping')
            except Exception as exc:
                self._lost(generation,str(exc))
                return

    def begin(self,on_audio,continuous=False):
        with self.lock:
            if not self.connected:
                raise RuntimeError('Connect your phone in Devices → External connections first')
            if self.session is not None:
                raise RuntimeError('The previous phone recording is still finishing')
            if self.sync_listening and self.listening is None:
                raise RuntimeError('Waiting for listening settings from the phone')
            self.session = uuid.uuid4()
            self.on_audio = on_audio
            self.error = None
            self.started,self.ended,self.start_sent = threading.Event(),threading.Event(),threading.Event()
            session = self.session
            generation = self.generation
            started,ended,sent = self.started,self.ended,self.start_sent
        def start():
            try:
                with self.lock:
                    if generation != self.generation or self.session != session:
                        return
                self.send('start',id=str(session),continuous=bool(continuous))
                sent.set()
                deadline = time.monotonic()+5
                while not started.is_set() and not ended.is_set() and time.monotonic()<deadline:
                    started.wait(.05)
                if not started.is_set() and not ended.is_set():
                    raise RuntimeError('Phone microphone did not become ready')
            except Exception as exc:
                with self.lock:
                    if generation == self.generation and self.session == session:
                        self._lost(generation,str(exc))
            finally:
                sent.set()
        threading.Thread(target=start,daemon=True).start()

    def finish(self):
        with self.lock:
            session = self.session
            sent = self.start_sent
        if session is None:
            return
        try:
            if not sent.wait(5):
                self.close()
                raise RuntimeError('Phone start request stalled; take cancelled')
            if not self.ended.is_set():
                self.send('stop',id=str(session))
            if not self.ended.wait(5):
                self.close()
                raise RuntimeError('Phone did not finish sending audio; take cancelled')
            if self.error:
                raise RuntimeError(self.error)
        finally:
            with self.lock:
                self.session = None
                self.on_audio = lambda data: None

    def _lost(self,generation,message):
        with self.lock:
            if generation != self.generation:
                return
            self.error = message
            self.started.set()
            self.ended.set()
            self.start_sent.set()
            self.close()
            self._status('Disconnected · '+message)
        threading.Thread(target=self.on_lost,daemon=True).start()

    def close(self):
        with self.lock:
            self.generation += 1
            self.connected = self.lab = self.share_history = False
            self.sync_listening = False
            self.listening = None
            self.library = queue.Queue(maxsize=3)
            stream,self.stream = self.stream,None
            self.writer = None
            if self.session is not None:
                self.error = self.error or 'Phone disconnected. Take cancelled'
            self.started.set()
            self.ended.set()
        if stream is not None:
            stream.close()
