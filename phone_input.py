"""Phone session state and recorder, independent of the Bluetooth implementation."""
import threading
import time
import uuid
from phone_protocol import CONTROL,PCM,RATE,VERSION,Writer,control,read_frame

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
        self.on_audio = lambda data: None
        self.on_action = lambda action: None
        self.on_lost = lambda: None
        self.on_status = lambda: None

    def _status(self,text):
        self.status = text
        self.on_status()

    def connect(self,address,stream_factory=None):
        from phone_bluetooth import BluetoothStream
        self.close()
        with self.lock:
            generation = self.generation
            stream = self.stream = (stream_factory or BluetoothStream)()
        self._status('Connecting to phone…')
        try:
            stream.connect(address)
            kind,payload = read_frame(stream)
            hello = control(payload) if kind == CONTROL else {}
            if hello.get('op') != 'hello' or hello.get('version') != VERSION or hello.get('rate') != RATE or hello.get('format') != 's16le-mono':
                raise ValueError('Incompatible Murmur Mic version or audio format')
            with self.lock:
                if generation != self.generation:
                    raise EOFError('Connection cancelled')
                self.writer = Writer(stream)
                self.writer.command('hello_ack',version=VERSION)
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
                        elif op == 'ended':
                            self.ended.set()
                            self._status('Phone connected · microphone off')
                        else:
                            self.error = str(msg.get('message','Phone microphone failed'))[:300]
                            self._status('Phone microphone error: '+self.error)
                            self.started.set()
                            self.ended.set()
                            threading.Thread(target=self.on_lost,daemon=True).start()
                elif op in ('request_start','request_stop'):
                    threading.Thread(target=self.on_action,args=(op,),daemon=True).start()
                elif op != 'pong':
                    raise ValueError('Unknown phone command')
        except Exception as exc:
            self._lost(generation,str(exc))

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

    def begin(self,on_audio):
        with self.lock:
            if not self.connected:
                raise RuntimeError('Connect your phone in Phone microphone first')
            if self.session is not None:
                raise RuntimeError('The previous phone recording is still finishing')
            self.session = uuid.uuid4()
            self.on_audio = on_audio
            self.error = None
            self.started.clear()
            self.ended.clear()
            session = str(self.session)
        try:
            self.send('start',id=session)
            if not self.started.wait(5) or self.error or not self.connected:
                raise RuntimeError(self.error or 'Phone microphone did not become ready')
        except Exception:
            try:
                self.send('stop',id=session)
            except Exception:
                pass
            with self.lock:
                self.session = None
            raise

    def finish(self):
        with self.lock:
            session = self.session
        if session is None:
            return
        try:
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
        self.close()
        self._status('Disconnected · '+message)
        threading.Thread(target=self.on_lost,daemon=True).start()

    def close(self):
        with self.lock:
            self.generation += 1
            self.connected = False
            stream,self.stream = self.stream,None
            self.writer = None
            if self.session is not None:
                self.error = self.error or 'Bluetooth disconnected; take cancelled'
            self.started.set()
            self.ended.set()
        if stream is not None:
            stream.close()
