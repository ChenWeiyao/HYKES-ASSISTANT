"""仅使用本机缓存，逐个流派连续购买 4 次，不连接游戏。"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stats import ROOT, CACHE, read, save
from guide import analyze, ranking, catalog_of, prefer_routes
from hud_view import make_view
import time,statistics
r=read(CACHE/"aramkit-0.json")
p,h=ranking({"aramkit":r})
d=read(CACHE/"dictionary-0.json")
items,meta=({int(k):v for k,v in d[z].items()} for z in ("items","meta"))
catalog=catalog_of(d["catalog"])
from collections import Counter
counts=Counter();errors=[];dur=[]
for i in sorted(h):
 data=read(CACHE/f"aramkit-{i}.json")
 detail={"aramkit":data}
 state=dict(champion=i,items=[],gold=901,combat=dict(critChance=0),skills=dict(Q=1,W=1,E=1,R=0),level=4,phase="InProgress",live=True,mayhem=True)
 g=analyze(state,h,detail,catalog,items,meta)
 for mode in g['style'].get('options',[]):
  state.update(items=[],playstyle=mode)
  for t in range(4):
   state['combat']['critChance']=sum((meta[k].get("critChance") or 0) for k in state['items'])
   now=time.perf_counter()
   g=analyze(state,h,detail,catalog,items,meta)
   v=make_view(state,[],g,'shop')
   dur.append((time.perf_counter()-now)*1000)
   counts['state']+=1
   keys=v.get("first_items",[])
   if len(keys)!=1:
    errors.append([i,mode,t,"num",len(keys)])
    break
   if keys[0] in [items[k] for k in state["items"]]:
    errors.append([i,mode,t,"owned",keys[0]])
    break
   if v.get('component'):
    counts["part"]+=1
    assert v['component']['target']==keys[0] and v['component']['cost']<=state['gold']
   builds=g['paths'] if prefer_routes(g['paths'],g['singles']) else g['singles']
   assert builds[0]['remaining'][0]==keys[0]
   state['items'].append(builds[0]["target_id"])
  counts['modes']+=1
summary=dict(champions=len(h),stats=dict(counts),median_ms=round(statistics.median(dur),2),p95_ms=round(statistics.quantiles(dur,n=20)[18],2),gaps=errors)
save(ROOT/'reports'/'route-sweep.json',summary)
print(str(summary)[:800])
assert not errors and counts["state"]==4*counts["modes"]
