"""Orbit. Screen view X right and Y up, depth from front face. Mirror once on export."""
import json
from math import sin, cos, pi
from pathlib import Path
import cadquery as cq

ROOT=Path(__file__).resolve().parent
D=json.loads((ROOT/'fit.json').read_text(encoding='utf-8'))
W,H,Z,T,A,R=[D[k] for k in ('width','height','depth','face','wall','radius')]
X,Y=W/2,H/2
BACK=Z-D['back']
SY=D['screen_y']
SX,SPY=-36,34.0
PW,PL,PT=D['pouch_space']
PX,PY=0,-29
SPW,SPL,SPT=D['speaker']
GW,GL=D['speaker_seat']
G=D['glass_seat']
P=D['key_pitch']
KY=D['button_y']+D['rest_gap']
KH=4
KZ=D['button_axis_z']-KH/2
PLAY=D['play']
KEYS=[('minus',-P,6.6), ('power',0,8.15), ('plus',P,6.6)]
SW,SL,ST=D['extension_socket']
UW,UH=D['plug_opening']
UX,UY,UZ=X-A-.45-SW/2,D['port_y'],D['port_z']
PEG=[(s*x,y) for s in (-1,1) for x,y in
     ((18.7,62.25),(46,60),(49.5,-30),(33,-63.55))]+[(0,-63.55),(-26,7.6),(-46.5,7.6)]
CREST=[(s*x,y) for s in (-1,1) for x,y in ((18.7,62.25),(26,7.6))]
FRAME=[(s*48.65,y) for s in (-1,1) for y in (-10,-49)]
assert GW>SPW and GL>SPL and abs(SX)+GW/2<=X-A+.001
assert SX+GW/2+.99 < -G/2 and SPY+GL/2<56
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
    # Separate face-down prints. The crest is open over the display and both suspension eyes.
    half=[(0,58.35),(12.6,58.35),(16,64.3),(21.1,64.3),(22.7,56.1),
          (29,53.5),(42,55.65),(48,53),(29,50.5),(22.4,52),(21.7,34),
          (27,27.8),(22,29.7),(21.9,25.6),(33.5,21.4),(48,13.0),
          (36,16),(29.2,14.1),(46.4,6.0),(32,9.5),(27.9,5.5),(23,5.5),
          (19,11.5),(12.7,13.3),(0,6.1)]
    shield=slab(half+[(-x,y) for x,y in half[-2:0:-1]],-1.4,1.4)
    shield=cq.Workplane(obj=shield).edges('|Z').fillet(.45).faces('<Z').edges().chamfer(.29).val()
    # Open center, vents, inset chevron and fine grooves give relief in single-color prints.
    holes=[box(0,SY,-2,36.4,36.4,3,4.8),
           slab([(0,10.3),(10.8,16.1),(5.1,15),(0,13.2),(-5.1,15),(-10.8,16.1)],-2,3)]
    for s in (-1,1):
        holes.append(slab([(s*x,y) for x,y in [(11.3,17.55),(17,19.15),(25.5,16.65),(18,17.4)]],-2,3))
        holes.append(slab([(s*x,y) for x,y in [(16.5,58.6),(19.4,62.45),(20,55.0)]],-1.55,.72))
    crest=join(cut(shield,holes),[stud(x,y) for x,y in CREST])
    # U-shaped pocket with 1 mm clearance behind the retaining lip. Insert from the top.
    outline=[(0,-63.8),(32,-63.8),(38,-61.7),(45.8,-61.7),(50.35,-56.5),
             (50.35,-6),(46.1,-1.45),(40,-1.45),(37.2,-5.8),(41,-7.7),
             (41,-48.9),(35,-54.0),(10,-54.0),(0,-57.2)]
    lip=slab(outline+[(-x,y) for x,y in outline[-2:0:-1]],-2.2,1.2)
    lip=cq.Workplane(obj=lip).edges('|Z').fillet(.78).faces('<Z').edges().chamfer(.53).val()
    # All spacers sit within the outline of the visible plate.
    pieces=[]
    for s in (-1,1):
        pieces.append(box(s*46.9,-31,-1.1,6.5,50,1.1,1.25))
        for y in (-18,-23,-28):
            lip=lip.cut(slab([(s*x,y+dy) for x,dy in [(43.2,0),(47.9,2.7),(47.9,1.1),(43.2,-1.6)]],-2.4,.78))
    pieces.append(box(0,-59.3,-1.1,83,4.5,1.1,1.35))
    frame=join(lip,pieces+[stud(x,y) for x,y in FRAME])
    return {'crest':crest,'frame':frame}

def keys():
    lower,upper=KZ-PLAY,KZ+KH+PLAY
    inside=Y-A
    collar=inside-1.8
    stop=collar-D['inward_limit']
    assert KY<stop-1.65
    b,u,c,parts=[],[],[],{}
    for name,x,w in KEYS:
        end=Y+(1.55 if x==0 else .52)
        k=join(box(x,(KY+collar+.45)/2,KZ,3.8,collar+.45-KY,KH,.45),[
            box(x,(collar+inside-.15)/2,KZ,9.45,inside-.15-collar,KH,.24),
            box(x,(inside-.55+end)/2,KZ,w,end-inside+.55,KH,.82)])
        if x==0:
            k=cut(k,[cyl(i,end+.3,KZ-1,.64,KH+2) for i in (-2.2,0,2.2)])
        parts[name]=k
        c.append(box(x,Y,lower,w+2*PLAY,2*A+1,Z))
        u.append(box(x,Y-A/2,upper,w-.12,A-.24,BACK-upper+.1))
        y=(stop+KY+.3)/2
        length=stop-KY-.3
        b.append(box(x,y,T-.1,9.25,length,lower-T+.1,.3))
        u.append(box(x,y,upper,3.8,length-.25,BACK-upper+.1,.35))
        for s in (-1,1):
            b.append(box(x+s*(1.9+PLAY+1.1),y,T-.1,2.2,length,BACK-T-.3,.25))
    return b,u,c,parts

def wing():
    # Elliptical scoops form one flowing fan. Left slots are open, right flutes blind.
    apertures=[]
    for sign in (-1,1):
        for i in range(9):
            x=sign*(24.8+2.68*i)
            bottom=27.1-11.2*(i/8)**.75
            top=39+12.3*(1-((i-5)/5.2)**2)
            if i==8: top-=4.4
            if i==0: bottom+=2.5
            length=top-bottom
            # Curved slots are cut from large annuli and cropped to a pill mask.
            y=(bottom+top)/2
            h=T+1.5 if sign<0 else 1.62
            rt=66+i*2.68
            cx=-sign*41.2
            outer=cyl(cx,37,-1,rt+.72,h)
            arc=outer.cut(cyl(cx,37,-2,rt-.72,h+2))
            tool=arc.intersect(box(x-sign*1.5,y,-2,8,length,7,2))
            apertures.append(tool)
    return apertures

def signature():
    """Recessed sunrise in the bare print. No support span longer than a thin line."""
    cuts=[]
    for i in range(31):
        angle=2*pi*i/31
        r=12.8
        length=3.8+4.3*(.5+.5*cos(5*angle))
        ray=box(0,r+length/2,-.1,.94,length,.63,.46)
        cuts.append(ray.rotate((0,0,0),(0,0,1),angle*180/pi).translate((0,-28.5,0)))
    cuts.append(cyl(0,-28.5,-.1,10.7,.63).cut(cyl(0,-28.5,-1,9.6,2)))
    for i in range(3):
        cuts.append(box(0,-28.5+3.2*(i-1),-.1,7.8 if i!=1 else 12,1.05,.63,.5))
    return cuts

def body():
    base=cq.Workplane(obj=box(0,0,0,W,H,BACK,R)).faces('<Z').edges().chamfer(1.12).val()
    base=base.cut(box(0,0,T,W-2*A,H-2*A,Z,R-A))
    cover=cq.Workplane(obj=box(0,0,BACK,W,H,Z-BACK,R)).faces('>Z').edges().chamfer(1.12).val()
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
    c.append(box(-16,3.85,6.7,11,5,12,1.7))
    # Two load-bearing bridges on the front tub, through-clearance in the lid.
    for s in (-1,1):
        x=s*33
        b.append(box(x,60.7,T-.1,21,9.4,BACK-T+.1,2.3))
        for tools,slack in ((c,0),(d,.65)):
            tools.append(box(x,59.85,-1,D['slot_width']+slack,D['slot_height']+slack,Z+2,2.2))
    # Speaker uses the outer wall and the display's left rail as shared walls.
    rails=box(SX,SPY,T-.1,GW+2.4,GL+2.4,5.8,5.5)
    rails=cut(rails,[box(SX,SPY,0,GW,GL,10,4.35),
                     box(SX,SPY-GL/2,0,8.6,6,10,1)])
    seat=box(SX,SPY,T-.1,GW+.65,GL+1,1.3,5.5).cut(
         box(SX,SPY,0,SPW-1.6,SPL-1.6,5,6.1))
    b.extend([rails,seat])
    for s in (-1,1):
        for t in (-1,1):
            z=T+1.2+SPT+.42
            u.append(box(SX+s*(SPW/2-1.3),SPY+t*10,z,2.5,6,BACK-z+.1,.6))
            # Short locators leave the edge free near plugs and ribbon.
            if s>0:
                b.append(box(s*(G/2+.7),SY+t*14.5,T-.1,1.4,11,6,.45))
            b.append(box(s*17.55,SY+t*(G/2+.68),T-.1,7.35,1.36,5.3,.5))
            z=D['pcb_back']+.45
            u.append(cyl(s*18.5,SY+t*17,z,1.45,BACK-z+.1))
        for j in (-1,0,1):
            d.append(box(s*18.5+j*1.9,SY+12.3,BACK-.5,1.1,3.2,4,.54))
    # Front display reveal. Its bevel opens outward.
    a=D['screen_window']
    c.extend([box(0,SY,-1,a,a,T+3,3.6),
              cq.Workplane(obj=box(0,SY,-1,a+4.2,a+4.2,3.4,5.7)).faces('>Z').edges().chamfer(3.4-.19).val().translate((0,0,-.24))])
    # Bell-shaped visual forms are mirrored, acoustic path only over the speaker.
    c.extend(wing())
    c.extend(signature())
    # A narrow half-tone line catches light around the display, away from the window corners.
    trim=box(0,SY,-.2,39.7,39.7,.74,6.55).cut(box(0,SY,-1,38,38,2,5.7))
    c.append(trim)
    for x in (-P,P):
        c.append(box(x,62,-.1,4.3,.86,.6,.4))
    c.append(box(P,62,-.1,.86,4.3,.6,.4))
    power=cyl(0,62,-.1,2.26,.62).cut(cyl(0,62,-1,1.44,3))
    c.extend([power.cut(box(0,64,-1,2.45,3,3)),box(0,63.55,-.1,.86,2.85,.65,.41)])
    # Side extension saddle. Seat is open for assembly until the lid drops in.
    bottom=UZ-ST/2-.32
    c.append(box(X,UY,UZ-UH/2,2*A+2,UW,Z))
    b.append(box(UX,UY,T-.1,SW+1,SL+3.5,bottom-T+.1,.7))
    u.extend([box(UX,UY,UZ+ST/2+.35,SW-.6,SL-.6,BACK-UZ-ST/2-.25,.6),
              box(X-A/2,UY,UZ+UH/2,A-.24,UW-.6,BACK-UZ-UH/2+.1)])
    for s in (-1,1):
        b.append(box(UX,UY+s*(SL/2+1.16),T-.1,SW+1.2,1.56,BACK-T-.2,.43))
        for x in (UX-SW/2-1.05,UX+SW/2+1):
            b.append(box(x,UY+s*(SL/2-1.12),T-.1,1.28,4.1,BACK-T-.2,.26))
    b.append(cyl(26,7.6,T-.1,2.45,3.4))
    for x,y in CREST+FRAME:
        c.append(cyl(x,y,-1,1.07,4.1))
    # Taper-fit pilots are outside the cell footprint.
    for x,y in PEG:
        b.append(cyl(x,y,T-.1,2.34,BACK-T+.1))
        c.append(cyl(x,y,BACK-4.5,D['peg_hole']/2,6))
        u.append(cq.Solid.makeCone(1.19,D['peg_root']/2,3.85,(x,y,BACK-3.8)))
    # Release notch in the service area, away from the pouch.
    c.append(box(X+.24,35,BACK-1.65,2.85,13,3,1.3))
    return dict(body=cut(join(base,b),c),lid=cut(join(cover,u),d),**k,**trim_parts())

def proxies():
    return dict(pouch=box(0,PY,T,PW,PL,PT,3.5),
                card=box(0,-30,-.7,86,54,.46,1.5),
                speaker=box(SX,SPY,T+1.2,SPW,SPL,SPT,4.8),
                glass=box(0,SY,T,G-.65,G-.65,2,1.8),
                pcb=box(0,SY,D['pcb_back']-1.6,40,39,1.6,2.3),
                socket=box(UX,UY,UZ-ST/2,SW,SL,ST,.75),
                plug=box(X+8,UY,UZ-4,19,15,8,.8),
                elbow=box(1.4,13.3,5.5,16,10.2,7,1.3),
                hookL=box(-33,59.85,-1,12,2.6,Z+2,1.25),
                hookR=box(33,59.85,-1,12,2.6,Z+2,1.25))

def gauges(p):
    # Reproduce the full top hardware band. No battery pocket on this plate.
    plane=box(0,35,-1,W+4,62,Z+3)
    return {name:(shape.intersect(plane).clean() if name in ('body','lid') else shape)
            for name,shape in p.items()}
