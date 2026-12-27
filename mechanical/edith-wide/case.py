"""Parametric Edith wide mechanical fit study. CAD axes: x right, y up, z into badge.
Run with Python 3.12 and CadQuery. Dimensions are in mm. No hardware drivers.
"""
import json
from pathlib import Path
from math import sin, cos, pi
import cadquery as cq

ROOT = Path(__file__).resolve().parent
D = json.loads((ROOT/'fit.json').read_text())
W, H, Z = [D['case_'+a] for a in ('width', 'height', 'depth')]
X, Y = W/2, H/2
T, WALL, R = D['skin'], D['wall'], D['radius']
BACK = Z - T
B, L, BT = D['pouch_space']
BX = -24.5 - B/2
SX, SY = (X+21)/2, 5.
SW, SL, ST = D['speaker_proxy']
PW, PL = [n+2*D['speaker_clearance_per_side'] for n in (SW,SL)]
P, AX, GAP = D['key_pitch'], D['switch_axis_z'], D['switch_rest_gap']
KZ, KH = AX-2.1, 4.2
KP, KV = D['key_side_play'], D['key_vertical_play']
F = Y-WALL
KY = D['switch_face_y'] + GAP
COLLAR = F-1.65
STOP = COLLAR - D['switch_stroke_limit']
KEYS = [('minus',-P,6.5), ('power',0.,8.15), ('plus',P,6.5)]
SOX, SOY, SOZ = D['socket_proxy']
UY, UZ = D['socket_y'], D['socket_z']
UW, UH = D['plug_clearance']
UX = X-2.5-SOX/2
PEG = [(x, s*(Y-3.8)) for x in (-X+11,-26,26,X-11) for s in (-1,1)]
G = D['glass_space']
BW, BL, BH = D['board_proxy']
PB = D['pcb_back_z']
assert BX-B/2 >= -X+WALL+1 and L/2 <= Y-7.7
assert T+1.2+ST+.5 < BACK and T+BT+1 < BACK
assert KZ-KV > T and KZ+KH+KV < BACK and KY > G/2-1
assert GAP > 0 and GAP < D['switch_stroke_limit']
assert SOY+.5 < UW and SOZ+.5 < UH and UZ+UH/2 < BACK
assert D['screen_opening']+3 < G and P > 9.55
assert SX+PW/2 < X-6 and SY-PL/2 > UY+UW/2+3

def box(x, y, z, w, h, d, r=0):
    assert min(w,h,d)>0, (w,h,d)
    q = cq.Workplane("XY").box(w,h,d,centered=(True,True,False))
    if r: q = q.edges("|Z").fillet(min(w*.499,h*.499,r))
    return q.val().translate((x,y,z))

def cyl(x,y,z,r,h):
    return cq.Solid.makeCylinder(r,h,(x,y,z))

def bond(base, pieces):
    return base.fuse(*pieces).clean() if pieces else base

def trim(base, pieces):
    return base.cut(*pieces).clean() if pieces else base

def peg(x,y,top,crest=None):
    rt = D['peg_tip_diameter']/2
    # Taper gives a smooth entry, with maximum grip close to the root.
    return cq.Solid.makeCone(rt,(crest or D['peg_crest_diameter'])/2,4.6,(x,y,top-4.6))

def key(x,w):
    # Flat, independent sliding parts. The stem is captive between two guides.
    stem = box(x,(KY+COLLAR+.4)/2,KZ,3.6,COLLAR+.4-KY,KH,.45)
    capend = Y + (1.75 if x==0 else .85)
    shoulder = box(x,(COLLAR+F-.15)/2,KZ,9.35,F-.15-COLLAR,KH,.28)
    cap = box(x,(F-.5+capend)/2,KZ,w,capend-F+.5,KH,.85)
    k = bond(stem,[shoulder,cap])
    # The middle key has a raised centre and two tactile scallops.
    if x==0:
        k = trim(k,[cyl(xx,capend+.4,KZ-1,.78,KH+2) for xx in (-2.15,2.15)])
    return k

def guides():
    base, lid, cuts = [], [], []
    for _,x,w in KEYS:
        bottom, upper = KZ-KV, KZ+KH+KV
        cuts.append(box(x,Y, bottom,w+2*KP,2*WALL+1,Z))
        lid.append(box(x,Y-WALL/2,upper,w-.16,WALL-.32,BACK-upper+.1))
        for y,h in [(STOP-2.5,5),(25.6,4.0)]:
            # Rails resist sideways motion. Their ends limit inward key travel.
            base.append(box(x,y,T-.1,8.9,h,bottom-T+.1,.45))
            for side in (-1,1):
                base.append(box(x+side*(1.8+KP+1.05),y,T-.1,2.1,h,
                                BACK-T-.2,.28))
            lid.append(box(x,y,upper,3.6,h-.35,BACK-upper+.1,.35))
    return base, lid, cuts

def badges():
    # Small recessed geometric marks on the print face, independent of fonts.
    out=[]
    for x in (-P,P):
        out.append(box(x,Y-7,-.1,4.4,.92,.65,.42))
    out.append(box(P,Y-7,-.1,.92,4.4,.65,.42))
    a = cyl(0,Y-7,-.1,2.42,.65).cut(cyl(0,Y-7,-.2,1.52,1))
    out.extend([a.cut(box(0,Y-4.7,-.5,2.45,3,1.5)),box(0,Y-5.3,-.1,.9,3.25,.65,.44)])
    # A custom five-bar registration mark on the blank name area.
    for i,h in enumerate([2.8,5.6,8.4,5.6,2.8]):
        out.append(box(BX+(i-2)*2.45,0,-.1,1.4,h,.7,.65))
    return out

def speaker():
    # Keep the surround clear. The seat contacts only the rigid outer lip.
    outside = box(SX,SY,T-.1,PW+3.2,PL+3.2,1.3,6)
    seat = outside.cut(box(SX,SY,0,SW-1.7,SL-1.7,6,6))
    rim = box(SX,SY,T-.1,PW+3.2,PL+3.2,6,6)
    rim = trim(rim,[box(SX,SY,0,PW,PL,9,4.4),
                     box(SX,SY-PL/2,0,10,7,10,.7)])
    slots=[]
    for i in range(-4,5):
        x=SX+i*2.52
        h=(34,33,30,26,18)[abs(i)]
        # Short bridges between the two rows keep the face rigid.
        for sign in (-1,1):
            slots.append(box(x,SY+sign*(h+2.2)/4,-1,1.36,(h-2.2)/2,T+2,.67))
    return [seat,rim],slots

def socket():
    # Rear-open port for a removable right-angle lead. Dimensions are a gauge.
    cut = [box(X,UY,UZ-UH/2,2*WALL+2,UW,Z)]
    foot = UZ-SOZ/2-.32
    base=[box(UX,UY,T-.1,SOX+1,SOY+4,foot-T+.1,.9)]
    lid=[box(UX,UY,UZ+SOZ/2+.35,SOX-.4,SOY-.6,BACK-UZ-SOZ/2-.25,.6),
         box(X-WALL/2,UY,UZ+UH/2,WALL-.3,UW-.55,BACK-UZ-UH/2+.1)]
    for s in (-1,1):
        base.append(box(UX,UY+s*(SOY/2+1.3),T-.1,SOX+1.2,1.8,BACK-T-.3,.45))
        for x in (UX-SOX/2-1.12,UX+SOX/2+1):
            base.append(box(x,UY+s*(SOY/2-1.1),T-.1,1.35,4.1,
                            BACK-T-.3,.25))
    return base,lid,cut

def housing():
    shell = cq.Workplane(obj=box(0,0,0,W,H,BACK,R)).faces("<Z").edges().chamfer(.85).val()
    shell = shell.cut(box(0,0,T,W-2*WALL,H-2*WALL,Z,R-WALL))
    window = D['screen_opening']
    opening = box(0,0,-1,window,window,T+3,2.6)
    # Flared reveal, open toward the face. First layer is the widest cut.
    taper = cq.Workplane(obj=box(0,0,-1,window+3.8,window+3.8,3.8,4.5)).faces(">Z").edges().chamfer(3.65).val()
    # Top of the tapered tool reaches final width at z ~1.05.
    taper = taper.translate((0,0,1.05-(2.8-3.65+1.9)))
    lid = cq.Workplane(obj=box(0,0,BACK,W,H,T,R)).faces(">Z").edges().chamfer(.8).val()
    base, posts, cuts = guides()
    # Smooth local thickening keeps the exterior flat. Ends clear both lid rails.
    posts.append(box(BX,0,BACK-.8,B-1.0,L-1.0,.9,5))
    seats, grille = speaker()
    sb,sl,sc = socket()
    base += seats + sb
    posts += sl
    cuts += [opening,taper]+grille+sc+badges()
    bc=[]
    for x,y in PEG:
        base.append(cyl(x,y,T-.1,3.45,BACK-T+.1))
        cuts.append(cyl(x,y,BACK-5.6,D['peg_bore']/2,6.6))
        posts.append(peg(x,y,BACK+.05))
    # Battery limits are smooth and open at the lead end. No rear boss enters this region.
    # The two smooth longitudinal walls support the lid outside the pouch bay.
    outer = BX-B/2 + X-WALL
    base.append(box(BX-B/2-(outer+.3)/2,0,T-.15,outer+.3,L-6,BACK-T+.15,.65))
    base.append(box(BX+B/2+.75,0,T-.15,1.5,L-6,BACK-T+.15,.72))
    # Rear-open, rounded wire relief below the supported central span.
    cuts.append(box(BX+B/2+.75,-35,6.8,5,10,Z,1.5))
    for y in (-L/2-.65,L/2+.65):
        base.append(box(BX-3,y,T-.1,B-16,1.3,5.25,.62))
    # Glass locators stop short of the switch bank, ribbon, microphones and plugs.
    for s in (-1,1):
        for t in (-1,1):
            base.append(box(s*(G/2+.75),t*15,T-.1,1.5,10.8,5.3,.5))
            base.append(box(s*17.55,t*(G/2+.75),T-.1,8.3,1.5,5.3,.5))
            # Clearance stops. Inspect actual PCB edges before changing these.
            posts.append(cyl(s*18.5,t*17,PB+.45,1.53,BACK-PB-.35))
        # Two microphone windows in the removable back.
        for j in range(-1,2):
            bc.append(box(s*18.5+j*2,12.4,BACK-1,1.16,3.4,T+2,.55))
    # Keeper ribs above rigid edges of the speaker, away from the cone.
    for s in (-1,1):
        for t in (-1,1):
            z=T+1.2+ST+.65
            posts.append(box(SX+s*(SW/2-1.55),SY+t*10,z,2.6,7,BACK-z+.1,.8))
    # Finger relief for reopening. There is no tool path into the battery bay.
    cuts.append(box(54,-Y-.3,BACK-2.1,14,3.2,3,1.5))
    shell = trim(bond(shell,base),cuts)
    lid = trim(bond(lid,posts),bc)
    return shell,lid

def build():
    shell,lid = housing()
    return dict(body=shell, lid=lid, **{name:key(x,w) for name,x,w in KEYS})

def gauges(parts):
    # Identical rail spacing and layer orientation to the full print.
    clip=box(0,(Y-24)/2,-1,45.4,Y+24,Z+3)
    sample=parts['body'].intersect(clip).clean()
    top=parts['lid'].intersect(clip).clean()
    base=box(0,0,0,33,10,7,2)
    bores=[cyl(i*11,0,1.4,D['peg_bore']/2+.05*i,8) for i in (-1,0,1)]
    plug=bond(box(0,0,BACK,10,10,T,1.5),[peg(0,0,BACK+.05)])
    speaker_gauge=parts['body'].intersect(box(SX,SY,-1,PW+6,PL+6,Z+3)).clean()
    port=box(X-SOX/2-3.5,UY,-1,SOX+7,UW+7,Z+3)
    return {'rail':sample,'keeper':top,'power':parts['power'],
            'driver_seat':speaker_gauge,'socket_seat':parts['body'].intersect(port).clean(),
            'socket_keeper':parts['lid'].intersect(port).clean(),
            'bore_strip':trim(base,bores+[box(-16,0,-1,3,2,10,.65)]),'pin':plug}

def proxies():
    # Clearance solids for collision detection and the viewer only.
    return dict(pouch=box(BX,0,T,B,L,BT,4),
                driver=box(SX,SY,T+1.2,SW,SL,ST,D['speaker_corner']),
                glass=box(0,0,T,G-.65,G-.65,D['glass_stack'],1.8),
                pcb=box(0,0,PB-BH,BW,BL,BH,2.3),
                socket=box(UX,UY,UZ-SOZ/2,SOX,SOY,SOZ,.8),
                cable=box(X+8,UY,UZ-4.05,19,15,8.1,.8))

if __name__=='__main__':
    for name,obj in build().items():
        print(name, obj.isValid(), len(obj.Solids()), round(obj.Volume(),1))
