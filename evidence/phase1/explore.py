"""Phase 1 exploration. Development rows only: the final 252 rows are never loaded."""
import sys, numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
HOLD=252; SEED=7
full=pd.read_csv(sys.argv[1]); df=full.iloc[:-HOLD].reset_index(drop=True)
print('dev rows',len(df),df.date.iloc[0],df.date.iloc[-1],'| held out from',full.date.iloc[-HOLD])
def feats(d):
    c,h,l,o,v=d.close,d.high,d.low,d.open,d.volume
    r=np.log(c).diff(); lv=np.log(v.clip(lower=1))
    return pd.DataFrame({'ret1':r,'ret5':r.rolling(5).sum(),'ret20':r.rolling(20).sum(),
      'vol20':r.rolling(20).std(),'volratio':r.rolling(5).std()/r.rolling(20).std(),
      'range':(h-l)/c,'clpos':((c-l)/(h-l).replace(0,np.nan)).fillna(.5),'gap':np.log(o/c.shift()),
      'relvol':lv-lv.rolling(20).median(),'ma20':c/c.rolling(20).mean()-1})
X=feats(df); y=(df.close.shift(-1)>df.close).astype(float); y.iloc[-1]=np.nan
base=y.shift(1).rolling(60,min_periods=20).mean().clip(.05,.95)  # labels matured at close t
ok=X.notna().all(axis=1)&y.notna()
models={'logreg_C0.01':lambda:make_pipeline(StandardScaler(),LogisticRegression(C=.01,max_iter=2000)),
 'logreg_C1':lambda:make_pipeline(StandardScaler(),LogisticRegression(C=1,max_iter=2000)),
 'rf_d3':lambda:RandomForestClassifier(300,max_depth=3,min_samples_leaf=30,random_state=SEED,n_jobs=4),
 'hgb':lambda:HistGradientBoostingClassifier(max_depth=2,learning_rate=.02,max_iter=100,min_samples_leaf=40,random_state=SEED)}
START=500; STEP=21
def walk(mk,window):
    p=pd.Series(np.nan,index=df.index)
    for s in range(START,len(df),STEP):
        tr=np.where(ok.values[:s])[0]   # row s-1 label uses close[s], known at close s
        if window: tr=tr[-window:]
        te=np.arange(s,min(s+STEP,len(df))); te=te[ok.values[te]]
        p.iloc[te]=mk().fit(X.iloc[tr],y.iloc[tr]).predict_proba(X.iloc[te])[:,1]
    return p
def report(name,p):
    m=p.notna()&y.notna()&base.notna(); yy,pp=y[m],p[m]; b=((base[m]-yy)**2); e=(pp-yy)**2
    tpr=(pp[yy==1]>.5).mean(); tnr=(pp[yy==0]<=.5).mean()
    folds=[(b.iloc[i:i+126].mean()-e.iloc[i:i+126].mean())>0 for i in range(0,len(e),126)]
    d=(b-e).values; rng=np.random.default_rng(SEED); n=len(d)
    bs=[d[np.concatenate([np.arange(i,i+10)%n for i in rng.integers(0,n,n//10+1)])[:n]].mean() for _ in range(2000)]
    print(f'{name:22s} n={n} brier={e.mean():.5f} base={b.mean():.5f} skill={1-e.mean()/b.mean():+.4f} acc={((pp>.5)==yy).mean():.3f} bal={(tpr+tnr)/2:.3f} beat_folds={sum(folds)}/{len(folds)} diffCI=[{np.quantile(bs,.025):+.5f},{np.quantile(bs,.975):+.5f}]')
print('--- walk-forward, refit every 21 sessions')
preds={}
for n,mk in models.items():
    for w in (None,500):
        k=f'{n}_{"exp" if w is None else w}'; preds[k]=walk(mk,w); report(k,preds[k])
m=preds['logreg_C0.01_exp'].notna()
report('const_expanding_rate',pd.Series(np.where(m,y.shift(1).expanding().mean(),np.nan),index=df.index))

# data drift
r=np.log(df.close).diff().values; lv=np.log(df.volume.values.astype(float))
REF=252
def stats(r,lv,t,W):
    rr,rv=r[t-W-REF+1:t-W+1],lv[t-W-REF+1:t-W+1]; cr,cv=r[t-W+1:t+1],lv[t-W+1:t+1]
    mad=np.median(np.abs(rv-np.median(rv)))*1.4826
    return (abs(np.log(cr.std()/rr.std())), abs(cr.mean()-rr.mean())/(rr.std()/np.sqrt(W)), abs(np.median(cv)-np.median(rv))/mad)
names=('vol_logratio','mean_z','volume_shift')
for W in (10,20,40):
    S=np.array([stats(r,lv,t,W) for t in range(REF+W,len(df))])
    half=len(S)//2
    q=np.quantile(S[:half],.99,axis=0)
    print(f'--- W={W} calibrate q99 on first half',dict(zip(names,q.round(3))),'q99 all dev',np.quantile(S,.99,axis=0).round(3))
    def episodes(flags,persist=2,cool=20):
        run=0;last=-10**9;n=0
        for i,f in enumerate(flags):
            run=run+1 if f else 0
            if run>=persist and i-last>=cool: n+=1;last=i
        return n
    thr=np.quantile(S,.99,axis=0)
    for tag,th in (('half1_q99',q),('alldev_q99',thr)):
        part=S[half:] if tag=='half1_q99' else S
        fl=(part>th).any(axis=1)
        print(f'  real history {tag}: daily flag rate={fl.mean():.3f} episodes/252={episodes(fl)*252/len(part):.2f}')
    # control and synthetic: circular block bootstrap of joint (return, volume) days
    rng=np.random.default_rng(SEED); pool=np.arange(1,len(df)); L=REF+W+60; onset=REF+W
    for scen in ('control','vol_x2','mean_minus1pct','volume_x2'):
        hit=0;delays=[]
        for rep in range(400):
            idx=np.concatenate([pool[(s+np.arange(20))%len(pool)] for s in rng.integers(0,len(pool),L//20+1)])[:L]
            a,b2=r[idx].copy(),lv[idx].copy()
            if scen=='vol_x2': a[onset:]*=2
            if scen=='mean_minus1pct': a[onset:]-=.01
            if scen=='volume_x2': b2[onset:]+=np.log(2)
            run=0
            for t in range(onset,onset+40):
                f=(np.array(stats(a,b2,t,W))>thr).any(); run=run+1 if f else 0
                if run>=2: hit+=1;delays.append(t-onset+1);break
        print(f'  synthetic {scen:15s} alarm_within_40={hit/400:.3f} median_delay={np.median(delays) if delays else None}')

# performance drift on matured labels: calibration-in-the-large z
p=preds['logreg_C0.01_exp']; m=p.notna()&y.notna(); pp,yy=p[m].values,y[m].values
for n in (20,40,60):
    z=np.array([(yy[i-n:i]-pp[i-n:i]).sum()/np.sqrt((pp[i-n:i]*(1-pp[i-n:i])).sum()) for i in range(n,len(pp)+1)])
    rng=np.random.default_rng(SEED)
    for th in (2.0,2.5):
        det=[(abs(((rng.random(n)<q)-.55).sum()/np.sqrt(n*.55*.45))>th) for q in [.30]*4000]
        nul=[(abs(((rng.random(n)<.55)-.55).sum()/np.sqrt(n*.55*.45))>th) for _ in range(4000)]
        print(f'perf n={n} z>{th}: real-history flag rate={np.mean(np.abs(z)>th):.3f} iid-control={np.mean(nul):.3f} synthetic(up .55->.30) power={np.mean(det):.3f}')
