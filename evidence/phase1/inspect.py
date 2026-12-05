import csv, hashlib, math, io, datetime as dt, collections
root='/home/zaramode/Z4RAmode/MLOps'
raw=open(root+'/raw/all_stocks.csv','rb').read(); cur=open(root+'/Project/data/nvda.csv','rb').read()
print('raw sha256',hashlib.sha256(raw).hexdigest()); print('nvda sha256',hashlib.sha256(cur).hexdigest())
print('eol raw CRLF',raw.count(b'\r\n'),'nvda CRLF',cur.count(b'\r\n'),'trailing newline',cur.endswith(b'\n'),'bom',cur[:3]==b'\xef\xbb\xbf')
lines=raw.splitlines(); out=[lines[0].rsplit(b',',1)[0]]+[l.rsplit(b',',1)[0] for l in lines[1:] if l.rsplit(b',',1)[1]==b'NVDA']
print('extract lines equal',out==cur.splitlines(),'n',len(out)-1)
for nl in (b'\n',b'\r\n'): print(nl,'byte equal',nl.join(out)+nl==cur)
rows=list(csv.DictReader(io.StringIO(cur.decode('utf-8-sig'))))
d=[dt.date.fromisoformat(r['date']) for r in rows]
o,h,l,c,v=[[float(r[k]) for r in rows] for k in ('open','high','low','close','volume')]
n=len(rows); print('range',d[0],d[-1],'cols',list(rows[0]))
print('sorted unique',d==sorted(set(d)),'weekend',sum(x.weekday()>4 for x in d))
print('bad ohlc',[str(d[i]) for i in range(n) if not(min(o[i],h[i],l[i],c[i])>0 and l[i]<=min(o[i],c[i]) and h[i]>=max(o[i],c[i]))])
print('bad volume',sum(x<0 or x!=int(x) for x in v),'zero',v.count(0),'nonfinite',sum(not math.isfinite(x) for a in (o,h,l,c,v) for x in a))
print('gaps days',collections.Counter((d[i]-d[i-1]).days for i in range(1,n)))
print('per year',collections.Counter(x.year for x in d))
dates=collections.Counter(l.split(b',')[0] for l in lines[1:]); mine={x.isoformat().encode() for x in d}
print('market dates (any ticker) missing for NVDA',[k.decode() for k in sorted(dates) if k not in mine])
r=[c[i]/c[i-1]-1 for i in range(1,n)]
big=sorted(range(len(r)),key=lambda i:-abs(r[i]))[:8]
print('largest moves',[(str(d[i+1]),round(r[i],3),c[i],c[i+1],round(o[i+1]/c[i]-1,3)) for i in big])
print('close min max',min(c),max(c),'ties',sum(x==0 for x in r),'up frac',sum(x>0 for x in r)/len(r))
for y in range(2013,2019):
    s=[r[i-1] for i in range(1,n) if d[i].year==y]; vv=sorted(v[i] for i in range(n) if d[i].year==y)
    m=sum(s)/len(s); print(y,'n',len(s),'up',round(sum(x>0 for x in s)/len(s),3),'vol_ann',round((sum((x-m)**2 for x in s)/len(s))**.5*252**.5,3),'medvolume',vv[len(vv)//2])
def ac(a,k):
    m=sum(a)/len(a); return sum((a[i]-m)*(a[i-k]-m) for i in range(k,len(a)))/sum((x-m)**2 for x in a)
print('acf ret',[round(ac(r,k),3) for k in range(1,6)],'acf |ret|',[round(ac([abs(x) for x in r],k),3) for k in range(1,6)])
