"""Opt-in, single-browser microphone. No listener is started at application startup."""
import datetime as dt
import http
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import ssl
import threading

from phone_protocol import MAX_FRAME


def local_addresses():
    # Include carrier-grade NAT addresses used by some Wi-Fi networks.
    addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
            probe.connect(('192.0.2.1',9))  # route lookup, no packet sent
            addresses.insert(0,probe.getsockname()[0])
    except OSError:
        pass
    return list(dict.fromkeys(a for a in addresses if any(
        ipaddress.ip_address(a) in ipaddress.ip_network(network)
        for network in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))))


def tls_identity(host, folder):
    """Only the leaf key is retained. The one-use issuer never goes to disk."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    ip = ipaddress.IPv4Address(host)
    folder = Path(folder) / str(ip)
    folder.mkdir(parents=True, exist_ok=True)
    public = folder / 'Murmur Mic.cer'
    bundle = folder / 'private.pem'
    now = dt.datetime.now(dt.timezone.utc)
    if not (public.exists() and bundle.exists() and
            x509.load_pem_x509_certificate(bundle.read_bytes()).not_valid_after_utc > now + dt.timedelta(days=1)):
        issuer = ec.generate_private_key(ec.SECP256R1())
        leaf = ec.generate_private_key(ec.SECP256R1())
        def name(label):
            return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
        authority = name('Murmur Mic ' + host + ' ' + secrets.token_hex(4))
        def cert(subject, key, ca):
            return (x509.CertificateBuilder().subject_name(subject).issuer_name(authority)
                    .public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now-dt.timedelta(hours=1)).not_valid_after(now+dt.timedelta(days=89))
                    .add_extension(x509.BasicConstraints(ca=ca,path_length=0 if ca else None),True)
                    .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
                    .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer.public_key()),False)
                    .add_extension(x509.KeyUsage(not ca,False,False,False,False,ca,ca,False,False),True))
        root = cert(authority,issuer,True).sign(issuer,hashes.SHA256())
        server = (cert(name(host),leaf,False)
                  .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]),False)
                  .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
                  .sign(issuer,hashes.SHA256()))
        pem = serialization.Encoding.PEM
        with open(bundle,'wb',opener=lambda path,flags:os.open(path,flags,0o600)) as f:
            f.write(server.public_bytes(pem))
            f.write(leaf.private_bytes(pem,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        public.write_bytes(root.public_bytes(serialization.Encoding.DER))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(bundle)
    return context,public


class BrowserStream:
    def __init__(self, folder=None):
        self.folder = folder or Path(os.environ['LOCALAPPDATA'])/'murmur'/'web-mic'
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.gate = threading.Lock()
        self.peer = self.url = None
        self.buffer = bytearray()
        self.token = secrets.token_urlsafe(24)

    def connect(self,host):
        from websockets.sync.server import serve
        from websockets.exceptions import ConnectionClosed
        context,self.public = tls_identity(host,self.folder)
        page = Path(__file__).with_name('phone_web.html').read_text(encoding='utf-8')
        def request(connection,req):
            if req.headers.get('Host') != self.authority:
                return connection.respond(http.HTTPStatus.FORBIDDEN,'Wrong host')
            if req.path == '/audio' and req.headers.get('Origin') == self.origin:
                return None
            if req.path not in ('/','/mic.js'):
                return connection.respond(http.HTTPStatus.NOT_FOUND,'Not found')
            script = req.path == '/mic.js'
            body = Path(__file__).with_name('phone_web.js').read_text(encoding='utf-8') if script else page
            response = connection.respond(http.HTTPStatus.OK,body)
            del response.headers['Content-Type']
            response.headers['Content-Type'] = 'text/javascript; charset=utf-8' if script else 'text/html; charset=utf-8'
            response.headers['Cache-Control'] = 'no-store'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.headers['Content-Security-Policy'] = (
                "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
                "frame-ancestors 'none'; base-uri 'none'; connect-src wss://" + self.authority)
            return response
        def accept(peer):
            try:
                supplied = peer.recv(timeout=6)
                with self.gate:
                    if (self.closed.is_set() or self.peer is not None or not isinstance(supplied,str)
                            or not secrets.compare_digest(supplied.encode(),self.token.encode())):
                        return
                    self.peer = peer
                    self.ready.set()
                self.closed.wait()
            except (TimeoutError, EOFError, OSError, ConnectionClosed):
                return
        server = serve(accept, host, 0, ssl=context, process_request=request, compression=None,
                       max_size=MAX_FRAME+4, max_queue=8, open_timeout=5, close_timeout=1,
                       ping_interval=5, ping_timeout=8, server_header=None)
        self.authority = f'{host}:{server.socket.getsockname()[1]}'
        self.origin = 'https://'+self.authority
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            self.url = self.origin+'/#'+self.token
            if not self.ready.wait(300) or self.closed.is_set():
                raise TimeoutError('Browser link expired or cancelled. Start a new link.')
        finally:
            self.url = None
            # Stop accepting clients immediately, preserving the authenticated one.
            threading.Thread(target=server.shutdown,kwargs={'close_connections':False},daemon=True).start()

    def sendall(self,data):
        self.peer.send(data)

    def recv(self,size):
        if not self.buffer:
            frame = self.peer.recv(timeout=12)
            if not isinstance(frame,bytes) or len(frame)<5 or int.from_bytes(frame[:4],'big')!=len(frame)-4:
                raise ValueError('Invalid browser audio packet')
            self.buffer.extend(frame)
        data = bytes(self.buffer[:size])
        del self.buffer[:size]
        return data

    def close(self):
        self.closed.set()
        self.ready.set()
