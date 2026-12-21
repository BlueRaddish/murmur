"""Windows authenticated RFCOMM client; no COM-port driver or third-party package."""
import ctypes as C
from ctypes import wintypes as W
import os
import threading
import uuid
from phone_protocol import SERVICE_UUID

class GUID(C.Structure):
    _fields_ = [('data',C.c_ubyte*16)]

class Address(C.Structure):
    # ws2bth.h explicitly uses pshpack1.h. Default ctypes alignment is wrong.
    _pack_ = 1
    _fields_ = [('family',W.USHORT),('address',C.c_ulonglong),('service',GUID),('port',W.ULONG)]

class SystemTime(C.Structure):
    _fields_ = [('parts',W.WORD*8)]

class Device(C.Structure):
    _fields_ = [('size',W.DWORD),('address',C.c_ulonglong),('device_class',W.ULONG),('connected',W.BOOL),('remembered',W.BOOL),('authenticated',W.BOOL),('last_seen',SystemTime),('last_used',SystemTime),('name',W.WCHAR*248)]

class Search(C.Structure):
    _fields_ = [('size',W.DWORD),('authenticated',W.BOOL),('remembered',W.BOOL),('unknown',W.BOOL),('connected',W.BOOL),('inquiry',W.BOOL),('timeout',W.BYTE),('radio',W.HANDLE)]

class RadioInfo(C.Structure):
    _fields_ = [('size',W.DWORD),('address',C.c_ulonglong),('name',W.WCHAR*248),('device_class',W.ULONG),('subversion',W.USHORT),('manufacturer',W.USHORT)]

def local_radio():
    api = C.WinDLL('BluetoothApis',use_last_error=True)
    api.BluetoothFindFirstRadio.argtypes = [C.POINTER(W.DWORD),C.POINTER(W.HANDLE)]
    api.BluetoothFindFirstRadio.restype = W.HANDLE
    api.BluetoothGetRadioInfo.argtypes = [W.HANDLE,C.POINTER(RadioInfo)]
    api.BluetoothFindRadioClose.argtypes = [W.HANDLE]
    kernel = C.WinDLL('kernel32',use_last_error=True)
    kernel.CloseHandle.argtypes = [W.HANDLE]
    size,radio = W.DWORD(4),W.HANDLE()
    find = api.BluetoothFindFirstRadio(C.byref(size),C.byref(radio))
    if not find:
        raise OSError('Turn on the PC Bluetooth adapter')
    try:
        info = RadioInfo()
        info.size = C.sizeof(info)
        error = api.BluetoothGetRadioInfo(radio,C.byref(info))
        if error:
            raise C.WinError(error)
        return {'name':info.name,'address':':'.join(f'{info.address:012X}'[i:i+2] for i in range(0,12,2))}
    finally:
        kernel.CloseHandle(radio)
        api.BluetoothFindRadioClose(find)

def diagnose():
    stream = BluetoothStream()
    stream.close()
    return {'radio':local_radio(),'paired_devices':paired_devices(),'rfcomm_socket':'created and closed','address_structure_bytes':C.sizeof(Address)}

def paired_devices():
    api = C.WinDLL('BluetoothApis',use_last_error=True)
    api.BluetoothFindFirstDevice.argtypes = [C.POINTER(Search),C.POINTER(Device)]
    api.BluetoothFindFirstDevice.restype = W.HANDLE
    api.BluetoothFindNextDevice.argtypes = [W.HANDLE,C.POINTER(Device)]
    api.BluetoothFindDeviceClose.argtypes = [W.HANDLE]
    search = Search(C.sizeof(Search),True,True,False,True,False,0,None)
    device = Device()
    device.size = C.sizeof(Device)
    handle = api.BluetoothFindFirstDevice(C.byref(search),C.byref(device))
    if not handle:
        error = C.get_last_error()
        if error in (0,259):
            return []
        raise C.WinError(error)
    result = []
    try:
        while True:
            if device.authenticated:
                result.append({'name':device.name,'address':':'.join(f'{device.address:012X}'[i:i+2] for i in range(0,12,2))})
            if not api.BluetoothFindNextDevice(handle,C.byref(device)):
                error = C.get_last_error()
                if error not in (0,259):
                    raise C.WinError(error)
                break
    finally:
        api.BluetoothFindDeviceClose(handle)
    return result

class BluetoothStream:
    """Socket-shaped owner; close also cancels a blocked connect/recv/send."""
    def __init__(self,lab=False):
        self.service = "c8a8b041-48ae-45bf-bd8b-7fd5e0e045f2" if lab else SERVICE_UUID
        if os.name != 'nt':
            raise OSError('Bluetooth microphone requires Windows')
        self.api = a = C.WinDLL('Ws2_32',use_last_error=True)
        a.WSAStartup.argtypes = [W.WORD,C.c_void_p]
        a.WSAGetLastError.restype = C.c_int
        a.socket.argtypes = [C.c_int,C.c_int,C.c_int]
        a.socket.restype = C.c_size_t
        a.connect.argtypes = [C.c_size_t,C.c_void_p,C.c_int]
        a.setsockopt.argtypes = [C.c_size_t,C.c_int,C.c_int,C.c_void_p,C.c_int]
        a.recv.argtypes = [C.c_size_t,C.c_void_p,C.c_int,C.c_int]
        a.send.argtypes = [C.c_size_t,C.c_void_p,C.c_int,C.c_int]
        a.shutdown.argtypes = [C.c_size_t,C.c_int]
        a.closesocket.argtypes = [C.c_size_t]
        data = C.create_string_buffer(512)
        error = a.WSAStartup(0x202,data)
        if error:
            raise OSError(error,'Cannot initialize Windows Bluetooth sockets')
        self.handle = a.socket(32,1,3)
        self.lock = threading.Lock()
        if self.handle == C.c_size_t(-1).value:
            error = a.WSAGetLastError()
            a.WSACleanup()
            raise OSError(error,'Bluetooth radio unavailable')

    def connect(self,address):
        value = W.ULONG(1)
        for option in (0x80000001,2):
            signed = C.c_int(option).value
            if self.api.setsockopt(self.handle,3,signed,C.byref(value),C.sizeof(value)):
                raise OSError(self.api.WSAGetLastError(),'Cannot require paired, encrypted Bluetooth')
        timeout = W.DWORD(8000)
        for option in (0x1005,0x1006):
            if self.api.setsockopt(self.handle,0xffff,option,C.byref(timeout),C.sizeof(timeout)):
                raise OSError(self.api.WSAGetLastError(),'Cannot set Bluetooth I/O timeout')
        target = Address(32,int(address.replace(':',''),16),GUID((C.c_ubyte*16).from_buffer_copy(uuid.UUID(self.service).bytes_le)),0)
        if self.api.connect(self.handle,C.byref(target),C.sizeof(target)):
            raise OSError(self.api.WSAGetLastError(),'Cannot connect. Open the matching app on the paired phone, tap Connect, then retry here.')

    def recv(self,size):
        if self.handle is None:
            return b''
        buf = C.create_string_buffer(size)
        n = self.api.recv(self.handle,buf,size,0)
        if n < 0:
            raise OSError(self.api.WSAGetLastError(),'Bluetooth read failed')
        return buf.raw[:n]

    def sendall(self,data):
        while data:
            if self.handle is None:
                raise EOFError('Bluetooth link closed')
            buf = C.create_string_buffer(data)
            n = self.api.send(self.handle,buf,len(data),0)
            if n <= 0:
                raise OSError(self.api.WSAGetLastError(),'Bluetooth write failed')
            data = data[n:]

    def close(self):
        with self.lock:
            handle,self.handle = self.handle,None
            if handle is not None:
                self.api.shutdown(handle,2)
                self.api.closesocket(handle)
                self.api.WSACleanup()
