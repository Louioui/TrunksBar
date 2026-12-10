"""Local public-only fault server for an actual native Safari walkthrough.

Build public-dist first, then run this file and open its printed gallery URL in
Safari. The first large photo waits30seconds; the second drops its connection;
the third returns503. Explicit photo retries succeed. HTML/JS requests each wait
400ms. This does not change Mac network settings or emulate bandwidth/OS offline.
Use UI observations and the request journal together; do not infer a timeout
screen that was not actually observed. Stop only this owned process afterward.
"""
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
from tempfile import mkdtemp
from threading import Lock
from hashlib import sha256
import json,socket,time


def main():
    root=Path(__file__).resolve().parents[1]/'public-dist'
    evidence=Path(mkdtemp(prefix='trunks-safari-network-'));lock=Lock()
    def record(value):
     with lock:
      with (evidence/'requests.jsonl').open('a') as out:out.write(json.dumps(value)+'\n')
    class Handler(SimpleHTTPRequestHandler):
     def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(root),**kwargs)
     def end_headers(self):self.send_header('Cache-Control','no-store');super().end_headers()
     def do_GET(self):
      u=urlsplit(self.path);retry='photo_retry' in parse_qs(u.query);began=time.monotonic()
      mode='ordinary'
      if u.path.endswith('/mtg3967-large.webp') and not retry:
       mode='thirty_second_image_delay';record({'path':u.path,'event':'delay_started','delay_seconds':30});time.sleep(30)
      elif u.path.endswith('/mtg4163-large.webp') and not retry:
       record({'path':u.path,'fault':'connection_closed_before_headers','retry':False})
       self.close_connection=True
       try:self.connection.shutdown(socket.SHUT_RDWR)
       except OSError:pass
       self.connection.close();return
      elif u.path.endswith('/mtg3971-large.webp') and not retry:
       record({'path':u.path,'fault':'http_503','retry':False});self.send_response(503);self.end_headers();return
      elif u.path.endswith(('.html','/','.js')):
       time.sleep(.4);mode='four_hundred_ms_request_delay'
      try:
       super().do_GET();record({'path':u.path,'mode':mode,'retry':retry,'elapsed_seconds':round(time.monotonic()-began,3),'write_completed':True})
      except (BrokenPipeError,ConnectionResetError):
       record({'path':u.path,'mode':mode,'retry':retry,'elapsed_seconds':round(time.monotonic()-began,3),'client_cancelled':True})
     def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    info={'origin':f'http://127.0.0.1:{server.server_port}','url':f'http://127.0.0.1:{server.server_port}/gallery/','faults':['30-second first photo','closed TCP connection on second photo','503 third photo'],'scope':'Native Safari local public snapshot; per-request delays and dropped image connection, not OS-wide offline or bandwidth emulation','style_sha256':sha256((root/'style.css').read_bytes()).hexdigest()}
    (evidence/'station.json').write_text(json.dumps(info,indent=2));Path('/tmp/trunks-safari-network-active.json').write_text(json.dumps({'evidence':str(evidence),**info}));print(json.dumps({'evidence':str(evidence),**info}),flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
