"""Read-only in-memory preview. No video/image files, no extra camera."""
import json
import os
import secrets
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlsplit

_meta = {}
_lock = threading.Lock()

def note(stage, details, mask=None):
    global _meta
    with _lock:
        _meta = {"stage":stage, "details":details, "mask":mask, "time":time.monotonic()}

def snapshot():
    with _lock:
        return dict(_meta)

class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

PAGE = """<!doctype html><meta charset=utf-8><title>JETANK live</title>
<style>body{font:16px system-ui;background:#15191f;color:#eee;margin:24px}img{width:min(42vw,448px);image-rendering:auto;border:1px solid #555}pre{white-space:pre-wrap}small{color:#bbb}</style>
<h2>JETANK live camera</h2><small>Read-only memory preview. No recording.</small>
<p><img id=raw alt="Camera"><img id=mask alt="HSV mask" style="display:none"></p><pre id=meta>Waiting...</pre>
<script>
const base=location.pathname.replace(/\/$/,'');
const urls={}; async function picture(el,name){let r=await fetch(base+'/'+name,{cache:'no-store'});if(!r.ok){el.style.display='none';return;}let u=URL.createObjectURL(await r.blob());if(urls[name])URL.revokeObjectURL(urls[name]);urls[name]=u;el.src=u;el.style.display='';}
async function tick(){try{let r=await fetch(base+'/meta',{cache:'no-store'});let d=await r.json();document.getElementById('meta').textContent=JSON.stringify(d,null,2);await picture(document.getElementById('raw'),'raw');if(d.has_mask)await picture(document.getElementById('mask'),'mask');else document.getElementById('mask').style.display='none';}catch(e){document.getElementById('meta').textContent='Disconnected / closed';document.getElementById('raw').style.display='none';document.getElementById('mask').style.display='none';}setTimeout(tick,450);}tick();
</script>"""

def start(drive):
    token=secrets.token_urlsafe(18)
    bind=os.environ.get("AGV_VIEW_BIND","127.0.0.1")
    port=int(os.environ.get("AGV_VIEW_PORT","8765"))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send(self,status,mime,data):
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Pragma","no-cache")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            try:
                path=urlsplit(self.path).path.rstrip("/")
                prefix="/"+token
                if path==prefix:
                    return self.send(200,"text/html; charset=utf-8",PAGE.encode())
                if not path.startswith(prefix+"/"):
                    return self.send(404,"text/plain",b"Not found")
                name=path[len(prefix)+1:]
                m=snapshot()
                fresh=time.monotonic()-m.get("time",-1e9)<1.5
                with drive.lock:
                    item=drive.latest
                    active=drive.active
                if name=="meta":
                    data={"mode":"driving" if active else "stopped",
                          "stage":m.get("stage","camera") if fresh else "camera",
                          "details":m.get("details",{}) if fresh else {},
                          "frame_age":None if item is None else round(time.monotonic()-item[1],2),
                          "has_mask":bool(fresh and m.get("mask") is not None)}
                    return self.send(200,"application/json",json.dumps(data).encode())
                if name=="raw" and item is not None and time.monotonic()-item[1]<1.5:
                    frame=item[2]
                elif name=="mask" and fresh and m.get("mask") is not None:
                    frame=m["mask"]
                else:
                    return self.send(404,"text/plain",b"No fresh frame")
                ok,buf=drive.cv2.imencode(".jpg",frame,[int(drive.cv2.IMWRITE_JPEG_QUALITY),75])
                if ok: return self.send(200,"image/jpeg",buf.tobytes())
                return self.send(503,"text/plain",b"Encode failed")
            except (BrokenPipeError,ConnectionResetError): pass
            except Exception:
                try: self.send(503,"text/plain",b"Preview unavailable")
                except Exception: pass
    try:
        s=Server((bind,port),Handler)
        threading.Thread(target=s.serve_forever,kwargs={"poll_interval":.2},daemon=True).start()
        print("LIVE CAMERA http://127.0.0.1:{}/{}".format(port,token), "bind",bind,flush=True)
        return s
    except Exception as e:
        print("LIVE CAMERA unavailable",repr(e),flush=True)
        return None

def stop(s):
    if s is not None:
        try: s.shutdown(); s.server_close()
        except Exception: pass
