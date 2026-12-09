import re, os, sys
sys.path.insert(0,'/tmp/repo'); sys.path.insert(0,'/tmp/repo/tests')
from fastapi.testclient import TestClient
from app.main import app
PW = os.environ.get("PACK_DEMO_PASSWORD")
if not PW:
    raise SystemExit("Set PACK_DEMO_PASSWORD to the demo-only password for the synthetic pack accounts; "
                     "it is never stored in this repository.")
def csrf(r):
    m=re.search(r'name="csrf_token" value="([^"]+)"',r.text); assert m; return m.group(1)
def mk(lang="ar",user="pack-admin"):
    c=TestClient(app, base_url="http://127.0.0.1:8000")
    p=c.get("/login")
    r=c.post("/login",data={"username":user,"password":PW,"csrf_token":csrf(p)},follow_redirects=False)
    assert r.status_code==303,(r.status_code,r.text[:300])
    c.get(f"/language/{lang}",follow_redirects=False)
    return c
import subprocess, json, pathlib, hashlib
OUT=pathlib.Path('/tmp/out'); OUT.mkdir(exist_ok=True)
def html2pdf(html, dest):
    html=html.replace('"/static/','"file:///tmp/repo/app/static/').replace("'/static/","'file:///tmp/repo/app/static/").replace('url(/static/','url(file:///tmp/repo/app/static/')
    html=re.sub(r'<script[^>]*>.*?</script>','',html,flags=re.S)
    h=pathlib.Path(str(dest)+'.html'); h.write_text(html,encoding='utf-8')
    subprocess.run(['google-chrome','--headless=new','--no-sandbox','--disable-gpu','--no-pdf-header-footer','--allow-file-access-from-files',f'--print-to-pdf={dest}','file://'+str(h)],check=True,capture_output=True,timeout=90)
