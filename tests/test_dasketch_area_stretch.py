# SPDX-License-Identifier: GPL-3.0-or-later
from PySide6.QtCore import QRectF
from PySide6.QtGui import QMatrix4x4,QVector3D as V

from core.group import Group,copy_group
from core.history import CompoundCommand,History
from core.mesh import Mesh
from core.scene import Scene
from tools.area_stretch import select_batches,_stage_closed_groups


def _box():
    m=Mesh()
    v=[V(0,0,0),V(2,0,0),V(2,1,0),V(0,1,0),
       V(0,0,1),V(2,0,1),V(2,1,1),V(0,1,1)]
    for seq in ((0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
        m.add_face([v[i] for i in seq])
    return m


def test_group_window_picks_both_depth_sides_without_neighbor():
    s=Scene()
    a,b=Group(_box()),Group(_box())
    s.groups.extend([a,b])
    batches=select_batches(s,lambda p:(p.x()*100,p.z()*100),QRectF(190,-3,20,108),(a,))
    assert len(batches)==1 and batches[0].group is a
    assert len(batches[0].selected)==4
    assert {v.position.y() for v in batches[0].selected}=={0.,1.}


def test_component_definition_and_nested_copy_are_isolated_and_undoable():
    s=Scene()
    inside=Group(_box(),"inside")
    inside.component=False
    a=Group(Mesh(),"shared")
    a.adopt([inside])
    b=copy_group(a,V(3,0,0))
    s.groups.extend([a,b])
    saved=a.mesh
    original=inside.mesh
    batches=select_batches(s,lambda p:(p.x()*100,p.z()*100),QRectF(190,-3,20,108),(a,))
    assert len(batches)==1 and len(batches[0].selected)==4
    replacement=_box()
    assert a.children[0] is inside and b.children[0].mesh is original
    h=History(s)
    assert h.execute(CompoundCommand(_stage_closed_groups(s,[(batches[0],replacement)])))
    assert a.mesh is not b.mesh and b.mesh is saved
    assert a.children[0].mesh is replacement and b.children[0].mesh is original
    assert a.is_component() and a.definition!=b.definition
    h.undo()
    assert a.mesh is b.mesh is saved and a.children[0] is inside
    h.redo()
    assert a.children[0].mesh is replacement and b.children[0].mesh is original
