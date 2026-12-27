"""Generate solid CAD, slicer plates and reproducible mechanical checks."""
from itertools import combinations
from zipfile import ZipFile, ZIP_DEFLATED
import sys
import json
import xml.etree.ElementTree as ET
from pathlib import Path
import trimesh
from case import (ROOT, D, T, W, H, BACK, Z, P, PEG, VISOR, FRAME, KEYS, KX, KZ, KH, body as build,
                  gauges, proxies, box, cq)

OUT = ROOT / 'prototype'
OUT.mkdir(exist_ok=True)
LOG = []

def check(parts):
    for name, obj in parts.items():
        assert obj.isValid() and len(obj.Solids())==1 and obj.Volume()>0, name

def clashes(parts, placeholders):
    for (a,u),(b,v) in combinations({**parts,**placeholders}.items(),2):
        c=u.intersect(v)
        if (a,b)==('body','lid'):
            # A deliberate small radial press fit is the only permitted overlap.
            assert len(c.Solids())==len(PEG), len(c.Solids())
            for solid in c.Solids():
                bb=solid.BoundingBox()
                assert any(abs(bb.center.x-x)<.01 and abs(bb.center.y-y)<.01 for x,y in PEG)
                assert bb.zmin>BACK-1.1 and bb.zmax<=BACK+.001 and bb.xlen<4.6 and bb.ylen<4.6
            LOG.append(f'Only designed taper interference at {len(PEG)} peg roots, {c.Volume():.3f} mm³ total.')
        elif a=='body' and b in ('frame','visor'):
            sites=FRAME if b=='frame' else VISOR
            assert len(c.Solids())==len(sites)
            for solid in c.Solids():
                bb=solid.BoundingBox()
                assert any(abs(bb.center.x-x)<.01 and abs(bb.center.y-y)<.01 for x,y in sites)
                assert bb.zmin>-.001 and bb.zmax<.6 and bb.xlen<2.3
            LOG.append(f'{b} contacts the housing only at its four intended peg fits.')
        else:
            assert c.Volume()<1.e-5, (a,b,c.Volume())
    # Sample the stroke including both hard limits.
    travel=D['inward_limit']
    for name,y,w,ty in KEYS:
        for dx in (-.15,travel/2,travel):
            for other,solid in {**parts,**placeholders}.items():
                if other==name: continue
                assert solid.intersect(parts[name].translate((dx,0,0))).Volume()<1.e-5, (other,name,dx)
        assert parts['body'].intersect(parts[name].translate((travel+.12,0,0))).Volume()>.001
        assert parts['body'].intersect(parts[name].translate((-.25,0,0))).Volume()>.001, name
        assert D['rest_gap']<travel
    # Exact pair and aperture checks at adverse relative displacements.
    for a,_,_,_ in KEYS:
        for b,_,_,_ in KEYS:
            if a!=b:
                gap=parts[a].translate((travel,0,0)).distance(parts[b].translate((-.15,0,0)))
                assert gap>=.30, (a,b,gap)
                if b=='power' or a=='power': LOG.append(f'{a} in and {b} out, minimum separation {gap:.3f} mm.')
    # Switch stems retract from their free position with tip travel after take-up.
    for name,y,w,ty in KEYS:
        for dx in [-.15,0,travel/2,travel]:
            push=max(0,dx-D['rest_gap'])
            tip=D['button_x']+push
            assert tip<=D['button_x']+.65
            rod=parts[name].translate((dx,0,0))
            plunger=box(tip+.55,ty,D['button_axis_z']-1.1,1.1,2.7,2.2,.21)
            assert rod.intersect(plunger).Volume()<1e-5
            assert abs(rod.distance(plunger)-max(0,D['rest_gap']-dx))<.0001
    LOG.append('Modelled stems take up 0.35 mm slack then move 0.50 mm. Real switch limits unknown.')
    LOG.append('Native right port, centred 15 x 7 mm external cable gauge through 16.8 x 7.6 mm clear opening.')
    LOG.append('All three push bars clear each other at opposite extremes.')
    LOG.append('Each key clears the shell in the rest, outward, mid-stroke and inward positions. Stops engage beyond travel.')
    LOG.append(f"Nominal key stroke {travel:.2f} mm from rest, including {D['rest_gap']:.2f} mm assumed gap. Measure switch before use.")
    LOG.append('Card, label, speaker, board, native socket and cable plug gauges clear all seven solids. No wire bend, plug engagement or real switch validated.')

def printshape(name,obj):
    if name in ('lid','keeper','pin','socket_keeper','pilot_lid'):
        obj=obj.rotate((0,0,0),(1,0,0),180)
    b=obj.BoundingBox()
    return obj.translate((-b.xmin,-b.ymin,-b.zmin))

def mesh(obj):
    vec,faces=obj.tessellate(.025,.09)
    m=trimesh.Trimesh(vertices=[v.toTuple() for v in vec],faces=faces,process=True)
    m.remove_unreferenced_vertices()
    assert m.is_volume and m.is_watertight and len(m.split(only_watertight=False))==1
    assert abs(m.volume/obj.Volume()-1)<.003
    return m

def plate(filename,solids,positions):
    # Core 3MF only. No machine code, material, adhesion or printer overrides.
    root=ET.Element('model',unit='millimeter',xmlns='http://schemas.microsoft.com/3dmanufacturing/core/2015/02')
    ET.SubElement(root,'metadata',name='Title').text='EDITH / Unpowered fit study'
    res=ET.SubElement(root,'resources')
    build=ET.SubElement(root,'build')
    bounds=[]
    for i,(name,(x,y)) in enumerate(positions.items(),start=1):
        m=solids[name]
        w,h,_=m.extents
        assert x>=2 and y>=2 and x+w<254 and y+h<254
        assert all(x+w+3<a or a+b+3<x or y+h+3<c or c+d+3<y for a,b,c,d in bounds), name
        bounds.append((x,w,y,h))
        obj=ET.SubElement(res,'object',id=str(i),name=name,type='model')
        gm=ET.SubElement(obj,'mesh')
        verts=ET.SubElement(gm,'vertices')
        for a,b,c in m.vertices:
            ET.SubElement(verts,'vertex',x=f'{a:.6f}',y=f'{b:.6f}',z=f'{c:.6f}')
        tri=ET.SubElement(gm,'triangles')
        for a,b,c in m.faces:
            ET.SubElement(tri,'triangle',v1=str(a),v2=str(b),v3=str(c))
        ET.SubElement(build,'item',objectid=str(i),transform=f'1 0 0 0 1 0 0 0 1 {x} {y} 0')
    dest=OUT/filename
    with ZipFile(dest,'w',compression=ZIP_DEFLATED) as f:
        f.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        f.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        f.writestr('3D/3dmodel.model',ET.tostring(root,encoding='utf-8',xml_declaration=True))
    imported=trimesh.load_scene(dest)
    assert len(imported.geometry)==len(positions)
    assert all(m.is_volume for m in imported.geometry.values())
    LOG.append(f'{filename} contains {len(positions)} individually watertight bodies. Plate bounds checked in mm.')

def run():
    p=build()
    q=gauges(p)
    check(p)
    check(q)
    clashes(p,proxies())
    # Design coordinates are read from the front. At the print bed the front
    # points down. Reflect once so that the native USB-C port is on the right.
    p={name:s.mirror('YZ') for name,s in p.items()}
    q={name:s.mirror('YZ') for name,s in q.items()}
    assert p['plus'].Center().y > p['power'].Center().y > p['minus'].Center().y
    assembly=cq.Assembly(name='EdithOrbit_R4')
    m={}
    display={}
    for name,obj in {**p,'pilot':q['body'],'pilot_lid':q['lid']}.items():
        if name in p:
            assembly.add(obj,name=name,color=cq.Color({'body':'#ED3424','lid':'#35393E','power':'#E4E3DB','frame':'#25282C','visor':'#25282C'}.get(name,'#212326')))
        pm=mesh(printshape(name,obj))
        m[name]=pm
        if name in p:
            dest=OUT/(name+'.stl')
            pm.export(dest)
            assert trimesh.load_mesh(dest).is_volume
            LOG.append(f'{name}  ' + ' x '.join(f'{a:.2f}' for a in pm.extents)+f' mm   {pm.volume/1000:.2f} cm³ solid')
        if '--visual' in sys.argv:
            v=mesh(obj)
            display[name]=[v.vertices.round(4).tolist(),v.faces.tolist()]
    assembly.export(str(OUT/'Edith-Orbit.step'))
    step=cq.importers.importStep(str(OUT/'Edith-Orbit.step'))
    assert len(step.solids().vals())==7 and all(s.isValid() for s in step.solids().vals())
    LOG.append('STEP readback contains seven valid solids. STL readback checks passed.')
    keys=dict(minus=(18,202),power=(96,202),plus=(174,202))
    plate('01-Top-fit.3mf',m,dict(pilot=(18,85),pilot_lid=(134,85),
                                  minus=(18,162),power=(96,162),plus=(174,162)))
    plate('02-Orbit.3mf',m,dict(body=(18,55),lid=(134,55),**keys))
    plate('03-Card-deck.3mf',m,dict(visor=(19,95),frame=(135,95)))
    if display:
        (OUT/'geometry.json').write_text(json.dumps(display,separators=(',',':')))
    LOG.append('Physical fit, lid retention, PETG properties, microphone performance and battery safety remain untested.')
    (OUT/'checks.txt').write_text('\n'.join(LOG)+'\n',encoding='utf-8')
    print(*LOG,sep='\n')

if __name__=='__main__':
    run()
