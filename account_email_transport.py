"""Direct TLS mail transports: public-only DNS, pinned socket, original TLS name."""
import ipaddress
import socket
import imaplib
import smtplib
import threading
_dns_slots=threading.BoundedSemaphore(4)

def _socket(host,port,timeout):
    return socket.create_connection((public_address(host,port),port),timeout)

def _tls(context,sock,host):
    try: return context.wrap_socket(sock,server_hostname=host)
    except BaseException:
        sock.close()
        raise

class PinnedIMAP(imaplib.IMAP4_SSL):
    def _create_socket(self,timeout):
        return _tls(self.ssl_context,_socket(self.host,self.port,timeout),self.host)

class PinnedSMTP(smtplib.SMTP):
    def _get_socket(self,host,port,timeout):
        return _socket(host,port,timeout)

class PinnedSMTPSSL(smtplib.SMTP_SSL):
    def _get_socket(self,host,port,timeout):
        return _tls(self.context,_socket(host,port,timeout),host)

def public_address(host,port,timeout=8):
    # A stuck OS resolver must not retain the credential-bearing auth worker.
    # Only this bounded number of resolver threads may exist at once.
    if not _dns_slots.acquire(blocking=False): raise TimeoutError('DNS busy')
    done=threading.Event(); result=[]
    def resolve():
        try: result.append(socket.getaddrinfo(host,port,type=socket.SOCK_STREAM))
        except Exception: result.append(None)
        finally: _dns_slots.release(); done.set()
    threading.Thread(target=resolve,daemon=True,name='mail-dns').start()
    if not done.wait(timeout): raise TimeoutError('Mail DNS timeout')
    answers=result[0]
    if not answers: raise ValueError('Mail DNS unavailable')
    addresses=[answer[4][0] for answer in answers]
    ips=[ipaddress.ip_address(value) for value in addresses]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise ValueError('Mail host must resolve exclusively to public addresses')
    return addresses[0]
