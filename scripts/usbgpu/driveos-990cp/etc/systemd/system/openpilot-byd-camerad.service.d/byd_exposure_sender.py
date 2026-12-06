"""D9 X2 bench: pair original Texp; publish original SOF/EOF mapped via PHC."""
import mmap, os, struct, sys, time
from collections import deque
from contextlib import ExitStack
from pathlib import Path
from msgq.visionipc import VisionIpcServer, VisionStreamType as V
from openpilot.cereal import messaging
W,H=1928,1208
N=W*H*3//2
R=struct.Struct('<6Q'); U=struct.Struct('<Q')
PERIOD=50_000_000; MAX_AGE=100_000_000; MAX_SKEW_US=5_000
root=Path(sys.argv[1]); t=time.monotonic_ns
with ExitStack() as stack:
 def mm(path,size=0):
  f=stack.enter_context(path.open('rb'));return stack.enter_context(mmap.mmap(f.fileno(),size,access=mmap.ACCESS_READ))
 fd=os.open('/dev/ptp0',os.O_RDONLY|os.O_CLOEXEC); stack.callback(os.close,fd); phc_id=(~fd<<3)|3
 sides=[(mm(root/(n+'.ctl'),8),mm(root/(n+'.meta')),[mm(root/f'{n}.{i}',N) for i in range(4)]) for n in ('narrow','wide')]
 streams=(V.VISION_STREAM_ROAD,V.VISION_STREAM_WIDE_ROAD); vipc=VisionIpcServer('camerad')
 for v in streams: vipc.create_buffers_with_sizes(v,8,W,H,N,W,W*H)
 vipc.start_listener()
 topics=('roadCameraState','wideRoadCameraState'); pm=messaging.PubMaster(list(topics))
 queues=[deque(maxlen=4),deque(maxlen=4)]; last=[0,0]; used=[0,0]; fid=0
 deadline=t()+PERIOD; last_pub=t(); report=t(); period_count=miss=window_gap=0; maxskew=0
 def anchor():
  for _ in range(8):
   a=t(); phc=time.clock_gettime_ns(phc_id); b=t()
   if b-a<=25_000:return (a+b)//2-phc
  return None
 previous_offset=offset=None
 while True:
  for i,(ctl,meta,slots) in enumerate(sides):
   k=U.unpack_from(ctl)[0]
   if not k or k==last[i]:continue
   if k<last[i]:raise RuntimeError('relay generation reset')
   off=(k&3)*R.size; row=R.unpack_from(meta,off)
   if row[0]!=k:continue
   _,source,sof,eof,_,exp=row
   if not 0<sof<=exp<=eof or not 0<eof-sof<100000:
    if last[i]==0: print('invalid source header',i,row,flush=True)
    last[i]=k;continue
   data=slots[k&3][:N]; end=U.unpack_from(ctl)[0]
   if end<k or (end>>2)-(k>>2)>2 or R.unpack_from(meta,off)!=row:continue
   last[i]=k; queues[i].append((exp,source,sof,eof,data))
  now=t()
  if now>=deadline:
   offset=anchor()
   if offset is not None and previous_offset is not None and abs(offset-previous_offset)>1_000_000:
    for q in queues:q.clear()
   if offset is not None:previous_offset=offset
   if offset is None:candidates=[]
   else:
    candidates=[(a,b) for a in queues[0] for b in queues[1] if a[0]>used[0] and b[0]>used[1] and abs(a[0]-b[0])<=MAX_SKEW_US and abs(a[2]-b[2])<=MAX_SKEW_US and all(0<=now-(r[3]*1000+offset)<=MAX_AGE for r in (a,b))]
   if candidates:
    pair=max(candidates,key=lambda r:(min(r[0][0],r[1][0]),-abs(r[0][0]-r[1][0])))
    for topic,r in zip(topics,pair):
     msg=messaging.new_message(topic,valid=True); cam=getattr(msg,topic)
     cam.frameId=fid; cam.frameIdSensor=r[1]&0xffffffff
     cam.timestampSof=r[2]*1000+offset; cam.timestampEof=r[3]*1000+offset
     cam.transform=[1.,0.,0.,0.,1.,0.,0.,0.,1.]; pm.send(topic,msg)
    for v,r in zip(streams,pair):vipc.send(v,r[4],fid,r[2]*1000+offset,r[3]*1000+offset)
    maxskew=max(maxskew,abs(pair[0][0]-pair[1][0]));window_gap=max(window_gap,now-last_pub)
    fid=(fid+1)&0xffffffff; last_pub=now; period_count+=1; used=[r[0] for r in pair]
   else:miss+=1
   deadline+=((now-deadline)//PERIOD+1)*PERIOD
   if deadline-last_pub<PERIOD-2_000_000:deadline=last_pub+PERIOD
  if now-report>=5_000_000_000:
   print(f'exposure paired frames={period_count} seconds={(now-report)/1e9:.3f} missed={miss} max_gap_ms={window_gap/1e6:.2f} max_Texp_skew_us={maxskew}',flush=True)
   report=now; period_count=miss=window_gap=maxskew=0
   if not fid: print('startup diagnostics',last,[len(q) for q in queues],offset,[(q[-1][0], (now-q[-1][3]*1000-offset)/1e6) if q and offset is not None else None for q in queues],flush=True)
  if now-last_pub>(8 if fid else 24)*1_000_000_000:raise RuntimeError('no fresh exposure pair')
  time.sleep(.0015)
