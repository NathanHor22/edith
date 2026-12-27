"""Orbit. Screen view X right and Y up, depth from front face. Mirror once on export."""
import json
from pathlib import Path
import cadquery as cq

ROOT=Path(__file__).resolve().parent
D=json.loads((ROOT/'fit.json').read_text(encoding='utf-8'))
W,H,Z,T,A,R=[D[k] for k in ('width','height','depth','face','wall','radius')]
X,Y=W/2,H/2
BACK=Z-D['back']
SY=D['screen_y']
CX=D['screen_x']
SX,SPY=-28,40.8
PW,PL,PT=D['pouch_space']
PX,PY=0,-29
SPW,SPL,SPT=D['speaker']
GW,GL=D['speaker_seat']
G=D['glass_seat']
P=D['key_pitch']
KX=D['button_x']-D['rest_gap']
KH=4.2
KZ=D['button_axis_z']-KH/2
PLAY=D['play']
# Label, side key centre, face height, switch centre. Viewed from the front.
KEYS=[('minus',9,4.6,SY-P), ('power',16,5.05,SY), ('plus',23,4.6,SY+P)]
SW,SL,ST=D['receptacle']
UW,UH=D['plug_opening']
UX,UY,UZ=D['port_mouth_x']-SW/2,SY,D['port_z']
PEG=[(s*x,y) for s in (-1,1) for x,y in
     ((18.7,62.25),(46,60),(49.5,-30),(33,-63.55))]+[(0,-63.55),(-2.6,41),(-49.55,3.05)]
VISOR=[(-38,9.2),(4,9.2),(4,51.8),(45,51.8)]
FRAME=[(s*48.65,y) for s in (-1,1) for y in (-10,-49)]
assert GW>SPW and GL>SPL and abs(SX)+GW/2<=X-A+.001
assert CX+G/2<X-A and SPY+GL/2<56 and CX-G/2>SX+GW/2
assert UY-UW/2>3
assert PW<=94 and PL<=64 and T+PT+1.4<Z-2.4
assert T+1.2+SPT+.4<BACK and KZ+KH+PLAY<BACK and ST<UH
assert 0<D['rest_gap']<D['inward_limit'] and D['slot_height']<4.2

def box(x,y,z,w,h,d,r=0):
    assert min(w,h,d)>0, (x,y,z,w,h,d)
    q=cq.Workplane("XY").box(w,h,d,centered=(True,True,False))
    if r: q=q.edges("|Z").fillet(min(w*.499,h*.499,r))
    return q.val().translate((x,y,z))

def cyl(x,y,z,r,h):
    return cq.Solid.makeCylinder(r,h,(x,y,z))

def join(shape,bits):
    return shape.fuse(*bits).clean() if bits else shape

def cut(shape,bits):
    return shape.cut(*bits).clean() if bits else shape

def slab(points,z,d):
    return cq.Workplane('XY').polyline(points).close().extrude(d).val().translate((0,0,z))

def stud(x,y):
    return cq.Solid.makeCone(1.12,.86,2.7,(x,y,-.1))

def trim_parts():
    # Screen to the right, left-hand number panel and a clear path for both strap clips.
    perimeter=[(-41,5.5),(-41,20),(-37.2,23.8),(-1,23.8),(-1,34.4),
               (1.5,37),(1.5,52),(5.5,56),(43.8,56),(49.65,50.15),
               (49.65,10.6),(44.55,5.5)]
    blank=slab(perimeter,-1.4,1.4)
    blank=cq.Workplane(obj=blank).edges('|Z').fillet(1.24).val()
    blank=cut(blank,[box(CX,SY,-2,36.4,36.4,3,4.6)])
    blank=cq.Workplane(obj=blank).faces('<Z').edges().chamfer(.46).val()
    cuts=[box(6.05,30,-1.6,.84,26,.75,.41),box(17.5,50.8,-1.6,14,1.08,.7,.51)]
    for i in range(3):
        x=28+i*3.8
        cuts.append(slab([(x-2.15,48.5),(x+.1,48.5),(x+2.45,53.1),(x+.2,53.1)],-2,3))
    for x,y in VISOR:
        cuts.append(cyl(x,y,-1.6,1.05,.68))
    visor=join(cut(blank,cuts),[stud(x,y) for x,y in VISOR])
    # Continuous U rail. The bottom scallop exposes the card edge while the shoulders retain it.
    outline=[(0,-63.75),(43.55,-63.75),(50.4,-56.9),(50.4,-5.95),
             (46.6,-2.15),(41,-2.15),(41,-52),(38.5,-54.5),(16,-54.5),
             (12,-58.5),(0,-58.5)]
    lip=slab(outline+[(-x,y) for x,y in outline[-2:0:-1]],-2.2,1.2)
    lip=cq.Workplane(obj=lip).edges('|Z').fillet(1.0).faces('<Z').edges().chamfer(.47).val()
    pieces=[]
    for s in (-1,1):
        pieces.append(box(s*46.9,-31,-1.1,6.5,50,1.1,1.25))
        pieces.append(box(s*29,-59.3,-1.1,25,4.5,1.1,1.35))
    frame=join(lip,pieces+[stud(x,y) for x,y in FRAME])
    return {'visor':visor,'frame':frame}

def keys():
    # Three flat push bars, two spaced bearing blocks per bar and an offset end.
    # No return springs in the shell. Test for binding against the real switch.
    lower,upper=KZ-PLAY,KZ+KH+PLAY
    inside=-X+A
    b,u,c,parts=[],[],[],{}
    for name,y,w,ty in KEYS:
        x0=-X-D['key_projection'][int(name=='power')]
        # A wider captive collar and a narrow bearing land define both motion limits.
        collar=inside+.15
        shoulder=collar+2.1
        stop=shoulder+D['inward_limit']
        h=2.10
        # Keep the same section perpendicular to the bend, including the steepest bar.
        start=-6.90
        bend=5.55
        slope=(ty-y)/(bend-start)
        delta=h*((1+slope*slope)**.5-1)/slope
        path=[(shoulder-.3,y-h),(start+delta,y-h),(bend+delta,ty-h),(KX,ty-h),
              (KX,ty+h),(bend-delta,ty+h),(start-delta,y+h),(shoulder-.3,y+h)]
        ramp=cq.Workplane(obj=slab(path,KZ,KH)).edges('|Z').fillet(.50).val()
        k=join(ramp,[box((collar+shoulder)/2,y,KZ,shoulder-collar,6.45,KH,.19),
                     box((x0+collar+.42)/2,y,KZ,collar+.42-x0,w,KH,.58)])
        if name=='power':
            k=cut(k,[cyl(x0-.17,y+i,KZ-1,.51,KH+2) for i in (-1.6,0,1.6)])
        parts[name]=k
        c.append(box(-X,y,lower,2*A+1,w+2*PLAY,Z))
        u.append(box(-X+A/2,y,upper,A-.24,w-.16,BACK-upper+.1))
        for start,end in ((stop,-37),(-17.6,-8.8)):
            cx=(start+end)/2
            b.append(box(cx,y,T-.1,end-start,6.98,lower-T+.1,.24))
            u.append(box(cx,y,upper,end-start-.45,4.1,BACK-upper+.1,.3))
            for side in (-1,1):
                thick=1.05 if (name=='plus' and side==1) else 2.2
                b.append(box(cx,y+side*(h+PLAY+thick/2),T-.1,end-start,thick,BACK-T-.3,.22))
    return b,u,c,parts

def intakes():
    cuts=[]
    for i in range(-3,4):
        w=34.4 - max(0,abs(i)-1)*3.5
        x,y=SX+i*.88,SPY+3.18*i
        port=box(0,0,-1,w,1.68,T+2,.8)
        cuts.append(port.rotate((0,0,0),(0,0,1),4.8).translate((x,y,0)))
    return cuts

def signature():
    # The card conceals a small repeated throttle mark in the bare shell.
    cuts=[]
    for i in (-1,0,1):
        stroke=box(0,0,-.1,1.2,16,.6,.58)
        cuts.append(stroke.rotate((0,0,0),(0,0,1),-28).translate((i*4.7,PY,0)))
    return cuts

def body():
    base=cq.Workplane(obj=box(0,0,0,W,H,BACK,R)).faces('<Z').edges().chamfer(1.12).val()
    base=base.cut(box(0,0,T,W-2*A,H-2*A,Z,R-A))
    cover=cq.Workplane(obj=box(0,0,BACK,W,H,Z-BACK,R)).faces('>Z').edges().chamfer(.58).val()
    b,u,c,k=keys()
    d=[]
    # Local smooth reinforcement over the pouch. Top and bottom walls carry the load.
    u.append(box(0,PY,Z-2.4,PW-.9,PL-1,.8,4.6))
    # Rounded, continuous bottom seat. No screw, hook or pin enters the bay.
    b.extend([box(0,-63,T-.1,91,4,BACK-T+.1,1.8),
              box(0,3.8,T-.1,95,1.6,BACK-T+.1,.62)])
    for s in (-1,1):
        b.append(box(s*48.7,-31.5,T-.1,3.4,59,BACK-T+.1,1.25))
    # Space for the wire bundle below the board. The shoulder has no sharp hook.
    c.append(box(-3.3,3.85,2.85,11,5,12,1.7))
    # Two load-bearing bridges on the front tub, through-clearance in the lid.
    for s in (-1,1):
        x=s*33
        b.append(box(x,60.7,T-.1,21,9.4,BACK-T+.1,2.3))
        for tools,slack in ((c,0),(d,.65)):
            tools.append(box(x,59.85,-1,D['slot_width']+slack,D['slot_height']+slack,Z+2,2.2))
    # Speaker uses the outer wall and the display's left rail as shared walls.
    rails=box(SX,SPY,T-.1,GW+2.4,GL+2.4,5.8,5.5)
    rails=cut(rails,[box(SX,SPY,0,GW,GL,10,4.35),
                     box(SX+GW/2,SPY-8,0,6,8.6,10,1)])
    seat=box(SX,SPY,T-.1,GW+.65,GL+1,1.3,5.5).cut(
         box(SX,SPY,0,SPW-1.6,SPL-1.6,5,6.1))
    b.extend([rails,seat])
    for s in (-1,1):
        for t in (-1,1):
            z=T+1.2+SPT+.42
            u.append(box(SX+s*10,SPY+t*(SPL/2-1.3),z,6,2.5,BACK-z+.1,.6))
            # USB mouth on the right. Guides stay off the three switch axes on the left.
            b.append(box(CX+s*14.5,SY+t*(G/2+.63),T-.1,8,1.26,6,.4))
            b.append(box(CX+s*(G/2+.66),SY+t*17.5,T-.1,1.32,5.2,5.3,.4))
            z=D['pcb_back']+.45
            u.append(cyl(CX+s*17,SY+t*18.5,z,1.45,BACK-z+.1))
        for j in (-1,0,1):
            d.append(box(CX-12.3,SY+s*18.5+j*1.9,BACK-.5,3.2,1.1,4,.54))
    # Front display reveal. Its bevel opens outward.
    a=D['screen_window']
    c.extend([box(CX,SY,-1,a,a,T+3,3.6),
              cq.Workplane(obj=box(CX,SY,-1,a+4.2,a+4.2,3.4,5.7)).faces('>Z').edges().chamfer(3.4-.19).val().translate((0,0,-.24))])
    c.extend(intakes())
    c.extend(signature())
    # A narrow half-tone line catches light around the display, away from the window corners.
    trim=box(CX,SY,-.2,39.7,39.7,.74,6.55).cut(box(CX,SY,-1,38,38,2,5.7))
    c.append(trim)
    # Side legends follow + / PWR / BOOT from top to bottom.
    for y in (9,23):
        c.append(box(-46,y,-.1,4.25,.84,.58,.41))
    c.append(box(-46,23,-.1,.84,4.25,.58,.41))
    power=cyl(-46,16,-.1,2.2,.6).cut(cyl(-46,16,-1,1.38,3))
    c.extend([power.cut(box(-46,18,-1,2.35,3,3)),box(-46,17.45,-.1,.82,2.68,.62,.4)])
    # Native USB-C cable notch. The back retains a 1.15 mm rim above the opening.
    bottom=UZ-UH/2
    c.append(box(X,UY,bottom,2*A+3,UW,Z))
    d.append(box(X,UY,BACK-.3,2*A+3,UW,UZ+UH/2-BACK+.3))
    for x,y in VISOR:
        b.append(cyl(x,y,T-.1,2.32,2.6))
    for x,y in VISOR+FRAME:
        c.append(cyl(x,y,-1,1.07,4.1))
    # Taper-fit pilots are outside the cell footprint.
    for x,y in PEG:
        b.append(cyl(x,y,T-.1,2.34,BACK-T+.1))
        c.append(cyl(x,y,BACK-4.5,D['peg_hole']/2,6))
        u.append(cq.Solid.makeCone(1.19,D['peg_root']/2,3.85,(x,y,BACK-3.8)))
    # Release notch in the service area, away from the pouch.
    c.append(box(X+.24,45,BACK-1.65,2.85,13,3,1.3))
    return dict(body=cut(join(base,b),c),lid=cut(join(cover,u),d),**k,**trim_parts())

def proxies():
    switches={name+'_switch':box(D['button_x']+2.65,ty,D['pcb_back'],4.0,4.5,2.9,.3)
              for name,_,_,ty in KEYS}
    return dict(**switches,pouch=box(0,PY,T,PW,PL,PT,3.5),
                card=box(0,-30,-.7,86,54,.46,1.5),
                decal=box(-19.5,14.65,-1.54,30,15,.14,1),
                speaker=box(SX,SPY,T+1.2,SPW,SPL,SPT,4.8),
                glass=box(CX,SY,T,G-.65,G-.65,2,1.8),
                pcb=box(CX,SY,D['pcb_back']-1.6,39,40,1.6,2.3),
                socket=box(UX,UY,UZ-ST/2,SW,SL,ST,.75),
                plug=box(D['port_mouth_x']+9.5,UY,UZ-D['plug_gauge'][1]/2,19,*D['plug_gauge'],.8),
                hookL=box(-33,59.85,-1,12,2.6,Z+2,1.25),
                hookR=box(33,59.85,-1,12,2.6,Z+2,1.25))

def gauges(p):
    # Reproduce the full top hardware band. No battery pocket on this plate.
    plane=box(0,33,-1,W+4,66,Z+3)
    return {name:(shape.intersect(plane).clean() if name in ('body','lid') else shape)
            for name,shape in p.items()}
