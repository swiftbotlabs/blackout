import sys,http.client,threading,itertools
host,n,s=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]) if len(sys.argv)>3 else 0; c=itertools.count(s+1); ok=[]
def w():
    h=http.client.HTTPConnection(host,timeout=30)
    for i in c:
        if i>s+n: return
        h.request('POST','/mutate?commitNow=true','{"set":[{"n":%d}]}'%i,{'Content-Type':'application/json'}); b=h.getresponse().read()
        if b'"code":"Success"' in b: ok.append(i)
t=[threading.Thread(target=w) for _ in range(24)]; [x.start() for x in t]; [x.join() for x in t]; print(len(ok))
