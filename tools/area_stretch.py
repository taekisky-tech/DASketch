# SPDX-License-Identifier: GPL-3.0-or-later
"""Stretch just the mesh points in a displayed rectangular region."""
from copy import copy
from dataclasses import dataclass
from math import isfinite
from types import SimpleNamespace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF, QVector3D

from core.group import Group, _copy_mesh, definition_name
from core.kept_components import names_in_use, numbered_name

from core.history import Command, CommandRejected, CompoundCommand, MoveVerticesCommand
from core.i18n import tr
from core.snap import POINT_SNAP_KINDS
from tools.base import Tool
from tools.select import _frame_projector

AXES = {"X": QVector3D(1, 0, 0), "Y": QVector3D(0, 1, 0), "Z": QVector3D(0, 0, 1)}
KEYS = {Qt.Key_X: "X", Qt.Key_Right: "X", Qt.Key_Y: "Y", Qt.Key_Left: "Y",
        Qt.Key_Z: "Z", Qt.Key_Up: "Z"}
COLORS = {"X": "#ff705a", "Y": "#76dd8b", "Z": "#61bfff"}
MAX_POINTS = 100_000
PREVIEW_LIMIT = 2000
VERTEX_RED = QColor("#f23b37")


@dataclass
class SelectionBatch:
    group: object
    mesh: object
    world: object
    path: tuple
    selected: list

    def map(self, point):
        return self.world.map(point) if self.world is not None else point

    def local_vector(self, delta):
        if self.world is None:
            return delta
        inverse, ok = self.world.inverted()
        if not ok:
            raise CommandRejected(tr("This group transform cannot be stretched."))
        return inverse.mapVector(delta)


def _allowed(scene, obj):
    return scene.entity_visible(obj) and scene.entity_selectable(obj)


def _point_allowed(scene, vertex):
    return all(_allowed(scene, item) for item in (*vertex.edges, *vertex.faces()))


def _scope(scene, roots, selected=(), parent=None, path=()):
    for group in roots:
        # Live arrays and billboards are generated placement/layout data,
        # not ordinary stretch geometry. Locked paths remain excluded.
        if (group.array is not None or group.billboard
                or group.locked or not _allowed(scene, group)):
            continue
        world = group.xform
        if parent is not None:
            world = parent if world is None else parent * world
        chain = path + (group,)
        if not selected or any(g in selected for g in chain):
            yield SelectionBatch(group, group.mesh, world, chain, [])
        yield from _scope(scene, group.children or (), selected, world, chain)


def select_batches(scene, project, rect, selected_groups=()):
    """Collect projected points in loose geometry and closed placements."""
    root = SelectionBatch(None, scene.mesh, None, (), [])
    groups = scene.groups if scene.edit_group is None else scene.edit_group.children
    roots=tuple(groups or ())
    selected=frozenset(selected_groups)
    batches = []
    traversed = 0
    from itertools import chain
    for batch in chain(() if selected_groups else (root,), _scope(scene, roots, selected)):
        # Array-backed SKP meshes expose a cheap count without materializing.
        count = getattr(batch.mesh, "vertex_count", None)
        n = count if isinstance(count, int) else len(batch.mesh.vertices)
        traversed += n
        if traversed > MAX_POINTS:
            raise ValueError(tr("Open a smaller group before stretching."))
        for vertex in batch.mesh.vertices:
            point = project(batch.map(vertex.position))
            if point is not None and rect.contains(QPointF(*point[:2])) and _point_allowed(scene,vertex):
                batch.selected.append(vertex)
        if batch.selected:
            batches.append(batch)
    return batches


class ReplaceStretchMesh(Command):
    """Replace only one group's mesh; keep its transform, flags, uid and children."""
    def __init__(self, group, before, after):
        self.group, self.before, self.after = group, before, after

    def do(self, scene):
        self.group.mesh = self.after
        scene.version += 1

    def undo(self, scene):
        self.group.mesh = self.before
        scene.version += 1



class ReplaceStretchTree(Command):
    """Swap the private definition of one placement without replacing its uid."""
    def __init__(self, original, revised):
        self.original=original
        self.before=(original.mesh,original.children,original.definition)
        self.after=(revised.mesh,revised.children,revised.definition)

    def _set(self,scene,state):
        self.original.mesh,self.original.children,self.original.definition=state
        scene.version+=1

    def do(self,scene):
        self._set(scene,self.after)

    def undo(self,scene):
        self._set(scene,self.before)


def _stage_closed_groups(scene, edits):
    """Copy only affected definition paths; do not mutate shared descendants."""
    commands=[]
    component_roots={}
    for batch,mesh in edits:
        first=next((i for i,g in enumerate(batch.path) if g.is_component()),None)
        if first is None:
            commands.append(ReplaceStretchMesh(batch.group,batch.mesh,mesh))
        else:
            key=batch.path[:first+1]
            component_roots.setdefault(key,{})[batch.path[first:]]=mesh
    taken=names_in_use(scene) if component_roots else set()
    for key, changes in component_roots.items():
        root=key[-1]
        touched={p[:depth] for p in changes for depth in range(1,len(p)+1)}
        def fork(group,path):
            revised=copy(group)
            if path in changes:
                revised.mesh=changes[path]
            elif group.is_component():
                # Mesh identity is the definition key, even for an empty
                # parent whose geometry lives entirely in children.
                revised.mesh=_copy_mesh(group.mesh)
            revised.children=[fork(child,path+(child,)) if path+(child,) in touched else child
                              for child in (group.children or ())]
            if group.is_component():
                base=definition_name(group) or tr("Component")
                revised.definition=numbered_name(base,taken)
                taken.add(revised.definition)
            return revised
        commands.append(ReplaceStretchTree(root,fork(root,(root,))))
    return commands


def axis_parameter(origin, direction, anchor, axis):
    """Find the coordinate along *axis* closest to the camera ray."""
    if origin is None or direction is None:
        return None
    d = direction.normalized()
    k = QVector3D.dotProduct(d, axis)
    denom = 1.0 - k * k
    if denom < .002:
        return None
    w = anchor - origin
    value = (k * QVector3D.dotProduct(d, w) - QVector3D.dotProduct(axis, w)) / denom
    return value if isfinite(value) else None


def plane_point(ray, anchor, normal):
    origin, direction = ray
    if origin is None or direction is None:
        return None
    den = QVector3D.dotProduct(direction, normal)
    if abs(den) < 1e-5:
        return None
    t = QVector3D.dotProduct(anchor - origin, normal) / den
    if not isfinite(t) or t < 0:
        return None
    return origin + direction * t


class AreaStretchTool(Tool):
    name = "Area Stretch"
    description = "Stretch vertices inside a two-click rectangle, including groups and component instances."
    allow_inferences = False
    allowed_snap_kinds = POINT_SNAP_KINDS

    @property
    def uses_snap(self):
        return bool(self.chosen and self.base is None)
    vcb_label = "Distance"

    def __init__(self):
        self._reset()

    def _reset(self):
        self.a = self.b = self.cursor = None
        self.mesh = self.context = self.version = self.anchor = None
        self.chosen = []
        self.batches = []
        self.cursor = None
        self.preview_edges = []
        self.axis = None
        self.auto_axis = None
        self.base_snap = None
        self.delta = None
        self.base = None
        self.selected_groups = ()

    def on_activate(self, viewport):
        self._reset()
        self.selected_groups = tuple(g for g in viewport.scene.selection if isinstance(g, Group))
        label = ("Only selected groups will be stretched. Click the first corner."
                 if self.selected_groups else "Click the first corner of the stretch rectangle.")
        viewport.flash_status(tr(label), 9000)
        viewport.update()

    def on_deactivate(self, viewport):
        self._reset()
        viewport.update()

    def on_cancel(self, viewport):
        self._reset()
        viewport.update()

    def _still_current(self, viewport):
        scene = viewport.scene
        return (scene.mesh is self.mesh and scene.edit_group is self.context
                and scene.content_version == self.version)

    def on_screen_press(self, viewport, pos):
        if self.chosen and not self._still_current(viewport):
            self._reset()
        if self.chosen:
            if self.base is None:
                self._pick_base(viewport,pos)
                return True
            self.on_screen_hover(viewport, pos)
            if self.delta is None:
                viewport.flash_status(tr("This direction is not visible here. Use a distance or change the view."), 8000)
            else:
                self._apply(viewport,self.delta)
            return True
        if self.a is None:
            self.a = self.b = QPointF(pos)
            viewport.flash_status(tr("Click the opposite corner to finish the rectangle."), 9000)
            return True
        self.b = self.cursor = QPointF(pos)
        self._select(viewport)
        return True

    def on_screen_drag(self, viewport, pos):
        # A held button never finishes a rectangle; only a second press does.
        if self.a is not None and not self.chosen:
            self.b = QPointF(pos)

    def on_screen_release(self, viewport, pos):
        pass

    def _select(self, viewport):
        rect = QRectF(self.a, self.b).normalized()
        if min(rect.width(), rect.height()) < 4:
            viewport.flash_status(tr("Click the opposite corner to finish the rectangle."), 9000)
            return
        scene = viewport.scene
        from core.outliner import locked_on_path
        if scene.edit_group is not None and locked_on_path(scene.groups, scene.edit_group):
            self._reset()
            viewport.flash_status(tr("Unlock it first"), 8500)
            return
        try:
            # Read live selection when the rectangle is confirmed. A nested
            # outliner selection is allowed; its parents are traversal only.
            self.selected_groups = tuple(g for g in scene.selection if isinstance(g,Group))
            self.batches = select_batches(scene, _frame_projector(viewport), rect, self.selected_groups)
        except ValueError as exc:
            self._reset()
            viewport.flash_status(str(exc), 8500)
            return
        self.chosen = [(batch, v) for batch in self.batches for v in batch.selected]
        if not self.chosen:
            self._reset()
            viewport.flash_status(tr("No editable vertices in this rectangle. Check hidden or locked geometry."), 8500)
            return
        self.mesh, self.context, self.version = scene.mesh, scene.edit_group, scene.content_version
        self.anchor = QVector3D(self.chosen[0][0].map(self.chosen[0][1].position))
        # Remember the affected points internally, but end the visible selection.
        self.a = self.b = None
        scene.clear_selection()
        viewport.set_hover(None)
        for batch in self.batches:
            selected = set(batch.selected)
            edges = set()
            for v in batch.selected:
                edges.update(v.edges)
                if len(edges) + len(self.preview_edges) >= PREVIEW_LIMIT:
                    break
            self.preview_edges.extend((batch.map(e.a), batch.map(e.b),e.v0 in selected,e.v1 in selected)
                                      for e in list(edges)[:max(0,PREVIEW_LIMIT-len(self.preview_edges))])
            if len(self.preview_edges) >= PREVIEW_LIMIT:
                break
        self._show_hint(viewport)

    def _show_hint(self, viewport):
        if self.base is None:
            msg = tr("{n} vertices selected. Click the move base point; X/Y/Z locks an axis.",
                     n=len(self.chosen))
        elif self.axis is None:
            msg = tr("Base point set. Move along an axis; X/Y/Z locks it. Click or type a distance.")
        else:
            msg = tr("{axis} axis · click the destination or type a distance then Enter.",axis=self.axis)
        viewport.flash_status(msg,14000)

    def _snap_base(self, viewport, pos):
        snap = viewport._snap_at(pos.x(),pos.y(),Qt.NoModifier)
        return snap if snap is not None and snap.kind in POINT_SNAP_KINDS else None

    def _pick_base(self, viewport, pos):
        snap = self._snap_base(viewport,pos)
        best = snap.point if snap is not None else None
        if best is None:
            model_point = getattr(viewport,"_model_point_at",None)
            best = model_point(pos.x(),pos.y()) if callable(model_point) else None
        if best is None:
            best = plane_point(viewport._pixel_to_ray(pos.x(),pos.y()),
                               self.anchor,viewport.camera.forward())
        if best is None:
            viewport.flash_status(tr("Could not place the base point in this view."),8000)
            return
        self.base = QVector3D(best)
        self.base_snap = None
        self.cursor = QPointF(pos)
        self.delta = QVector3D()
        self._show_hint(viewport)
        viewport.update()

    def _auto_axis(self, viewport, project, screen, p):
        dx,dy=p.x()-screen[0],p.y()-screen[1]
        length=(dx*dx+dy*dy)**.5
        if length < 3.:
            return None
        depth=viewport._depth_of(self.base)
        step=max(.01,min(1000.,.12*abs(depth or 1.)))
        scores={}
        for name,axis in AXES.items():
            tip=project(self.base+axis*step)
            if tip is None:
                tip=project(self.base-axis*step)
            if tip is None:
                continue
            x,y=tip[0]-screen[0],tip[1]-screen[1]
            axis_len=(x*x+y*y)**.5
            if axis_len >= 4.:
                scores[name]=abs(x*dx+y*dy)/(axis_len*length)
        if not scores:
            return None
        best=max(scores,key=scores.get)
        if self.auto_axis in scores and scores[best]-scores[self.auto_axis]<.07:
            return self.auto_axis
        return best

    def _delta(self, viewport, p):
        project = _frame_projector(viewport)
        screen = project(self.base)
        if screen is None:
            return None
        name=self.axis or self._auto_axis(viewport,project,screen,p)
        if name is None:
            return None
        ra = viewport._pixel_to_ray(screen[0],screen[1])
        rb = viewport._pixel_to_ray(p.x(),p.y())
        axis = AXES[name]
        a = axis_parameter(*ra,self.base,axis)
        b = axis_parameter(*rb,self.base,axis)
        if a is None or b is None:
            return None
        if self.axis is None:
            self.auto_axis=name
        return axis*(b-a)

    def on_screen_hover(self, viewport, pos):
        if not self.chosen:
            if self.a is not None:
                self.b = QPointF(pos)
                return True
            return False
        if not self._still_current(viewport):
            self._reset()
            viewport.update()
            return False
        self.cursor = QPointF(pos)
        if self.base is None:
            self.base_snap=self._snap_base(viewport,self.cursor)
            return True
        self.delta = self._delta(viewport,self.cursor)
        if self.delta is not None:
            d = QVector3D.dotProduct(self.delta,AXES[self.axis or self.auto_axis])
            viewport.measurementChanged.emit(f"{d * 1000:,.1f} mm")
        return True

    @property
    def start_point(self):
        return self.anchor

    def claims_key(self, key, modifiers):
        return bool(self.chosen and key in KEYS and not modifiers)

    def on_key(self, viewport, key, modifiers):
        if key == Qt.Key_Escape and (self.a is not None or self.chosen):
            self.on_cancel(viewport)
            viewport.flash_status(tr("Area stretch canceled; model not changed."), 5000)
            return True
        if self.chosen and key in KEYS and not modifiers:
            self.axis = KEYS[key]
            self.on_screen_hover(viewport, self.cursor or self.b)
            self._show_hint(viewport)
            viewport.update()
            return True
        return False

    def on_value(self, viewport, value):
        if not self.chosen or isinstance(value, tuple):
            return False
        if self.base is None:
            self._show_hint(viewport)
            return False
        try:
            distance = float(value)
        except (TypeError,ValueError):
            return False
        if not isfinite(distance):
            return False
        return self._apply(viewport,AXES[self.axis or self.auto_axis or "X"]*distance)

    def _apply(self, viewport, delta):
        if not self._still_current(viewport):
            self._reset()
            return False
        length = delta.length()
        if not isfinite(length) or length < 1e-6 or length > 10000:
            return False
        scene = viewport.scene
        if any((batch.group is not None and
                (batch.group.mesh is not batch.mesh or any(not _allowed(scene,g) for g in batch.path)))
               or any(not _point_allowed(scene,v) for v in batch.selected)
               for batch in self.batches):
            self._reset()
            return False
        commands = []
        edits = []
        try:
            for batch in self.batches:
                positions = [v.position for v in batch.selected]
                local = batch.local_vector(delta)
                if batch.group is None:
                    commands.append(MoveVerticesCommand(positions, local, carry_textures=True))
                    continue
                # Build replacements off the live scene. A rejected weld on
                # any selected mesh leaves every original untouched.
                clone = _copy_mesh(batch.mesh)
                work = SimpleNamespace(mesh=clone, version=0)
                MoveVerticesCommand(positions, local, carry_textures=True).do(work)
                edits.append((batch,clone))
            commands.extend(_stage_closed_groups(scene,edits))
        except CommandRejected as exc:
            viewport.flash_status(str(exc),8000)
            return False
        ok = viewport.history.execute(CompoundCommand(commands))
        if ok:
            self._reset()
            viewport.window().activate_select_tool()
            viewport.flash_status(tr("Area stretched. Click Area Stretch to run again."), 8000)
        else:
            reason = getattr(viewport.history, "last_rejected", None)
            viewport.flash_status(str(reason or tr("Stretch could not be applied.")), 8000)
        viewport.update()
        return ok

    def _draw_selected_points(self, viewport, painter, project, delta):
        """Keep the selection visible independently of the box and axis ink."""
        points = QPolygonF()
        seen = set()
        width,height=viewport.width(),viewport.height()
        for batch,v in self.chosen:
            px=project(batch.map(v.position)+delta)
            if px is None or not (-4<=px[0]<=width+4 and -4<=px[1]<=height+4):
                continue
            key=(round(px[0]),round(px[1]))
            if key in seen:
                continue
            seen.add(key)
            points.append(QPointF(*px[:2]))
        if points.isEmpty():
            return
        painter.setPen(QPen(QColor("#fff6f3"),8.,Qt.SolidLine,Qt.RoundCap))
        painter.drawPoints(points)
        painter.setPen(QPen(VERTEX_RED,5.,Qt.SolidLine,Qt.RoundCap))
        painter.drawPoints(points)

    def draw_overlay(self, viewport, painter):
        if self.a is None and not self.chosen:
            return
        painter.save()
        try:
            if not self.chosen:
                rect = QRectF(self.a,self.b).normalized()
                painter.setPen(QPen(QColor("#43bfff"),1.4,Qt.DashLine))
                painter.setBrush(QColor(30,150,225,28))
                painter.drawRect(rect)
                return
            project=_frame_projector(viewport)
            if self.base is None:
                self._draw_selected_points(viewport,painter,project,QVector3D())
                if self.base_snap is not None:
                    viewport._draw_snap_indicator(painter,self.base_snap)
                return
            axis=self.axis or self.auto_axis
            color=QColor(COLORS.get(axis,"#43bfff"))
            painter.setPen(QPen(color,1.4))
            painter.setBrush(Qt.NoBrush)
            xy=project(self.base)
            if xy is not None:
                at=QPointF(*xy[:2])
                painter.drawEllipse(at,4.,4.)
                if axis is not None:
                    tip=project(self.base+AXES[axis])
                    if tip is not None:
                        d=QPointF(tip[0]-xy[0],tip[1]-xy[1])
                        length=(d.x()**2+d.y()**2)**.5
                        if length>1.:
                            arrow=d*(75./length)
                            painter.drawLine(at-arrow,at+arrow)
                            painter.drawText(at+arrow+QPointF(6.,-4.),axis)
            delta=self.delta if self.delta is not None else QVector3D()
            if delta.lengthSquared()>=1e-10:
                target=project(self.base+delta)
                if xy is not None and target is not None:
                    painter.drawLine(QPointF(*xy[:2]),QPointF(*target[:2]))
                    painter.drawEllipse(QPointF(*target[:2]),3.,3.)
                for a,b,ma,mb in self.preview_edges:
                    pa=project(a+delta if ma else a)
                    pb=project(b+delta if mb else b)
                    if pa is not None and pb is not None:
                        painter.drawLine(QPointF(*pa[:2]),QPointF(*pb[:2]))
            self._draw_selected_points(viewport,painter,project,delta)
        finally:
            painter.restore()

