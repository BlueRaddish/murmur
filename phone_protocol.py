"""Bounded binary framing shared by the Bluetooth peer and offline checks."""
import json
import struct
import threading

SERVICE_UUID = 'c8a8b041-48ae-45bf-bd8b-7fd5e0e045f1'
VERSION = 1
RATE = 16000
MAX_FRAME = 65536
CONTROL, PCM = 1, 2

def read_exact(stream, size):
    parts = bytearray()
    while len(parts) < size:
        chunk = stream.recv(size-len(parts))
        if not chunk:
            raise EOFError('Phone disconnected')
        parts.extend(chunk)
    return bytes(parts)

def read_frame(stream):
    size, = struct.unpack('!I',read_exact(stream,4))
    if not 1 <= size <= MAX_FRAME:
        raise ValueError('Invalid phone frame length')
    packet = read_exact(stream,size)
    if packet[0] not in (CONTROL,PCM):
        raise ValueError('Unknown phone frame type')
    return packet[0],packet[1:]

def control(payload):
    message = json.loads(payload.decode('utf-8'))
    if not isinstance(message,dict) or not isinstance(message.get('op'),str):
        raise ValueError('Invalid phone control message')
    return message

class Writer:
    def __init__(self,stream):
        self.stream,self.lock = stream,threading.Lock()

    def send(self,kind,payload):
        size = len(payload)+1
        if not 1 <= size <= MAX_FRAME:
            raise ValueError('Phone message too large')
        with self.lock:
            self.stream.sendall(struct.pack('!IB',size,kind)+payload)

    def command(self,op,**fields):
        self.send(CONTROL,json.dumps(dict(op=op,**fields),separators=(',',':')).encode('utf-8'))
