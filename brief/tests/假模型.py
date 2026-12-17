"""假的模型接口，只在本机一个空闲端口上。按 OpenAI 流式格式回。规矩由调用方给：rule(body) → (状态码, 文字, usage 或 None)"""
import json, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
class 假接口:
    def __init__(s,rule,name='假'):
        s.log=[]; s.rule=rule
        class H(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.0'
            def log_message(self,*a): pass
            def do_POST(self):
                b=json.loads(self.rfile.read(int(self.headers['Content-Length']))); code,text,usage=rule(b)
                s.log.append(dict(code=code,model=b['model'],key=self.headers.get('Authorization','')[7:],size=len(json.dumps(b['messages'],ensure_ascii=False))))
                if code!=200:
                    self.send_response(code); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(json.dumps({'error':{'message':text}},ensure_ascii=False).encode()); return
                self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.end_headers()
                w=lambda j:self.wfile.write(('data: '+(j if isinstance(j,str) else json.dumps(j,ensure_ascii=False))+'\n\n').encode())
                w({'choices':[{'index':0,'delta':{'content':text}}]}); w({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})
                if usage: w({'choices':[],'usage':usage})
                w('[DONE]')
        s.srv=ThreadingHTTPServer(('127.0.0.1',0),H); s.port=s.srv.server_port; assert s.port not in (8770,8081,3000,3001,6099,6100)
        s.url='http://127.0.0.1:%d/v1/chat/completions'%s.port; threading.Thread(target=s.srv.serve_forever,daemon=True).start()
def 文(b):
    out=[]
    for m in b['messages']:
        c=m.get('content')
        if isinstance(c,str): out.append(c)
        elif c: out+= [x.get('text','') if x['type']=='text' else '<图>' for x in c]
    return '\n'.join(out)
