"""DASketch side semantic edits for an approved DWG-linked opening and its adjacent wall."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QLabel,QComboBox,QDoubleSpinBox,QDialogButtonBox,QMessageBox
from .complex_native import bounds

def frame_info(mapping,plan):
    out=[]
    for g in mapping['objects']:
        if g.get('role') not in ('door_frame','window_frame'):continue
        o=next((x for x in plan['openings'] if x['source_handles']==g['source_handles']),None)
        if o is None:continue
        b=bounds(o['polygon_mm']);axis=0 if b[2]-b[0]>b[3]-b[1] else 1
        width=b[axis+2]-b[axis]
        walls=[x for x in mapping['objects'] if x.get('role')=='wall' and set(g['source_handles'])<=set(x['source_handles'])]
        out.append({'frame':g,'opening':o,'width':width,'axis':axis,'wall':walls[0] if len(walls)==1 else None})
    return out

class EditDialog(QDialog):
    def __init__(self,mapping,plan,parent=None,selected_id=None):
        super().__init__(parent);self.setWindowTitle('DA Studio | 연결된 벽·문·창 수정');self.setMinimumWidth(475);self.items=frame_info(mapping,plan);self.payload=None
        layout=QVBoxLayout(self);msg=QLabel('선택한 창호 및 인접 벽을 함께 수정합니다. 원본 대신 연결 작업본으로 반영하며, 충돌하거나 해석이 불확실한 경우 수정하지 않습니다.');msg.setWordWrap(True);layout.addWidget(msg)
        form=QFormLayout();self.mode=QComboBox();self.mode.addItem('창호 폭 / 위치','opening');self.mode.addItem('연결 벽체 길이','wall_length');form.addRow('수정 방식',self.mode)
        self.frame=QComboBox();form.addRow('창호 / 연결 벽체',self.frame)
        for i,d in enumerate(self.items):
            g=d['frame'];role='창' if g['role']=='window_frame' else '문'
            self.frame.addItem(f'{i+1:02d}  {role}   폭 {d["width"]:g} mm   {g["source_handles"][0]}',g['id'])
            if selected_id==g['id'] or (d['wall'] and selected_id==d['wall']['id']):self.frame.setCurrentIndex(i)
        self.width=QDoubleSpinBox();self.width.setDecimals(1);self.width.setRange(100,20000);self.width.setSuffix(' mm');form.addRow('변경 폭',self.width)
        self.shift=QDoubleSpinBox();self.shift.setDecimals(1);self.shift.setRange(-10000,10000);self.shift.setSuffix(' mm');form.addRow('벽 방향 위치 이동 (+/-)',self.shift)
        self.side=QComboBox();self.side.addItem('시작점 (작은 좌표)','start');self.side.addItem('끝점 (큰 좌표)','end');form.addRow('벽체에서 이동할 경계',self.side)
        self.delta=QDoubleSpinBox();self.delta.setDecimals(1);self.delta.setRange(-10000,10000);self.delta.setSuffix(' mm');form.addRow('벽체 길이 변화량 (+/-)',self.delta)
        layout.addLayout(form);self.detail=QLabel();self.detail.setWordWrap(True);layout.addWidget(self.detail)
        self.buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);self.buttons.button(QDialogButtonBox.Ok).setText('연결 수정 적용');self.buttons.button(QDialogButtonBox.Cancel).setText('취소');self.buttons.accepted.connect(self.accept_edit);self.buttons.rejected.connect(self.reject);layout.addWidget(self.buttons)
        self.frame.currentIndexChanged.connect(self.refresh);self.mode.currentIndexChanged.connect(self.refresh);self.refresh()
    def refresh(self,*args):
        mode=self.mode.currentData();a=mode=='opening'
        self.width.setEnabled(a);self.shift.setEnabled(a);self.side.setEnabled(not a);self.delta.setEnabled(not a)
        i=self.frame.currentIndex()
        if i<0:self.buttons.button(QDialogButtonBox.Ok).setEnabled(False);self.detail.setText('승인된 창호가 없습니다.');return
        d=self.items[i];self.width.setValue(d['width']);self.shift.setValue(0);self.delta.setValue(0)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(a or d['wall'] is not None)
        self.detail.setText(('X축' if d['axis']==0 else 'Y축')+f' 방향, 현재 폭 {d["width"]:g} mm. '+('연결 벽체 확인됨.' if d['wall'] else '연결 벽체가 모호하므로 벽체 길이 수정은 제한됩니다.'))
    def accept_edit(self):
        i=self.frame.currentIndex()
        if i<0:return
        d=self.items[i];kind=self.mode.currentData()
        if kind=='opening':
            if abs(self.width.value()-d['width'])<.01 and not self.shift.value():return
            self.payload=(d['frame']['id'],{'kind':'opening','new_width_mm':self.width.value(),'shift_mm':self.shift.value()})
        else:
            if not d['wall'] or not self.delta.value():return
            self.payload=(d['wall']['id'],{'kind':'wall_length','opening_id':d['frame']['id'],'side':self.side.currentData(),'delta_mm':self.delta.value()})
        self.accept()
