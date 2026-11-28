"""Draws assets/pangolink.svg: a line-art pangolin whose scales are tiles laid along the body.
Run: python3 scripts/tools/draw_icon.py"""
import math
W, H = 200, 100
body = ("M10 70 C13 64 24 58 36 54 C44 51 48 48 54 44 C74 26 104 18 130 24 C154 30 170 44 178 60 "
        "C184 72 186 84 180 92 C176 97 168 96 168 90 C168 86 172 85 174 87 "
        "C174 80 170 72 162 66 C152 60 140 60 128 62 C116 66 100 68 86 68 C72 68 62 68 54 69 "
        "C44 70 32 72 22 72 C16 72 12 72 10 70 Z")
# spine (top line) samples to orient the scale rows
def bez(p0,p1,p2,p3,t):
    return tuple((1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t*t*c+t**3*d for a,b,c,d in zip(p0,p1,p2,p3))
segs=[((54,44),(74,26),(104,18),(130,24)),((130,24),(154,30),(170,44),(178,60)),((178,60),(184,72),(186,84),(180,92))]
spine=[bez(*s,t/40) for s in segs for t in range(40)]
tiles=[]  # (draw order key, path)
step=8.2
acc=0; last=spine[0]
for i,(x,y) in enumerate(spine[1:],1):
    acc+=math.dist(last,(x,y)); last=(x,y)
    if acc<step: continue
    acc=0
    px,py=spine[i-1]; ang=math.atan2(y-py,x-px)
    nx,ny=-math.sin(ang),math.cos(ang)
    depth = min(46, (x-46)*1.5) if x<130 else max(8, 46-(x-130)*0.8)
    k=0; dd=1
    while dd<depth+4:
        off=(k%2)*step/2
        cx,cy=x+math.cos(ang)*off+nx*dd, y+math.sin(ang)*off+ny*dd
        L=12 if x<150 else 9; w=4.4 if x<150 else 3.4
        dx,dy=math.cos(ang)*0.9+nx*0.42, math.sin(ang)*0.9+ny*0.42   # back and a little down
        m=math.hypot(dx,dy); dx,dy=dx/m,dy/m
        qx,qy=-dy,dx
        fx,fy=cx-dx*L*0.45, cy-dy*L*0.45     # rounded front
        tx,ty=cx+dx*L*0.55, cy+dy*L*0.55     # pointed back
        path=(f"M{tx:.1f} {ty:.1f}C{cx+qx*w:.1f} {cy+qy*w:.1f} {fx+qx*w*1.1:.1f} {fy+qy*w*1.1:.1f} {fx:.1f} {fy:.1f}"
              f"C{fx-qx*w*1.1:.1f} {fy-qy*w*1.1:.1f} {cx-qx*w:.1f} {cy-qy*w:.1f} {tx:.1f} {ty:.1f}Z")
        tiles.append(((-x, -dd), path))   # tail and lower rows first; head and top rows end on top
        dd+=w*1.7; k+=1
tiles.sort()
scales=[t[1] for t in tiles]
legs=("M50 64C50 74 49 80 50 86Q49 89 45 89L40 90Q41 93 47 93L56 93Q60 93 60 89C60 82 61 74 63 66"
      "M41 90q-4 0-6 3M45 91q-3 1-4 4M49 92q-2 1-2 4"
      "M96 62C95 72 97 80 99 86Q98 89 94 89L89 90Q90 93 96 93L109 93Q113 93 113 89C113 80 116 72 118 62"
      "M90 90q-4 0-6 3M94 91q-3 1-4 4M98 92q-2 1-2 4")
face="M13 69.5q4 0 7-1"  # mouth
svg=f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="PangoLink">
  <title>PangoLink</title>
  <defs><clipPath id="pl-body"><path d="{body}"/></clipPath></defs>
  <g fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
    <path d="{legs}" stroke-width="2"/>
    <path d="{body}" fill="var(--pl-bg, #fff)" stroke-width="2.2"/>
    <g clip-path="url(#pl-body)" stroke-width="1.2" fill="var(--pl-bg, #fff)">{''.join(f'<path d="{d}"/>' for d in scales)}</g>
    <path d="{body}" stroke-width="2.2"/>
    <path d="M50 47C46 54 45 62 48 69" stroke-width="1.6"/>
    <path d="M40 55q5-3 6 2q-1 4-5 3" stroke-width="1.5"/>
    <path d="{face}" stroke-width="1.4"/>
  </g>
  <circle cx="29" cy="60" r="1.8" fill="currentColor"/>
</svg>
'''
open('assets/pangolink.svg','w').write(svg)
print(len(scales),'scales', len(svg),'bytes')
