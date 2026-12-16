# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive, local adjustments for a generated still image."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QButtonGroup,QCheckBox,QFrame,QGridLayout,QHBoxLayout,
    QLabel,QPushButton,QScrollArea,QSlider,QVBoxLayout,QWidget)

CONTROLS = (
    ("brightness","밝기",-100), ("contrast","대비",-100),
    ("saturation","채도",-100), ("temperature","색온도",-100),
    ("highlights","밝은 영역",-100), ("shadows","어두운 영역",-100),
    ("sharpen","선명도",0), ("blur","흐림",0),
)
MAX_OUTPUT_PIXELS=40_000_000
MAX_EDGE=16384

def allowed_scale(image, scale):
    if image is None or image.isNull() or scale not in (1,2,4):
        return False
    w,h=image.width()*scale,image.height()*scale
    return w*h<=MAX_OUTPUT_PIXELS and max(w,h)<=MAX_EDGE

def _soften(a,r):
    """Separable box blur, using short strips rather than full-image float buffers."""
    width=a.shape[1]
    pad=np.pad(a,((0,0),(r,r),(0,0)),mode="edge")
    h=pad[:,:width].copy()
    for j in range(1,2*r+1):
        h+=pad[:,j:j+width]
    h/=2*r+1
    height=a.shape[0]
    pad=np.pad(h,((r,r),(0,0),(0,0)),mode="edge")
    v=pad[:height].copy()
    for j in range(1,2*r+1):
        v+=pad[j:j+height]
    v/=2*r+1
    return v

def process(image, values, scale=1, detail=False):
    if not allowed_scale(image,scale):
        raise ValueError("이 이미지에는 해당 배율을 적용할 수 없습니다. 최대 4천만 픽셀입니다.")
    params={k:max(lo,min(100,int(values.get(k,0))))/100 for k,_,lo in CONTROLS}
    rgb=image
    if any(params.values()) or detail:
        base=image.convertToFormat(QImage.Format.Format_RGBA8888)
        rgb=base.copy()
        h,w=base.height(),base.width()
        a=np.frombuffer(base.constBits(),dtype=np.uint8).reshape(h,base.bytesPerLine())[:,:4*w].reshape(h,w,4)
        b=np.frombuffer(rgb.bits(),dtype=np.uint8).reshape(h,rgb.bytesPerLine())[:,:4*w].reshape(h,w,4)
        rad=max(1,round(params["blur"]*4)) if params["blur"] else 0
        sharp=params["sharpen"]*.85+(.22 if detail else 0)
        halo=rad+(1 if sharp else 0)
        for y in range(0,h,96):
            end=min(h,y+96); lo=max(0,y-halo); hi=min(h,end+halo)
            c=a[lo:hi,:,:3].astype(np.float32)/255
            l=c@np.array([.2126,.7152,.0722],dtype=np.float32)
            boost=params["highlights"]*.28*l**2+params["shadows"]*.28*(1-l)**2
            c+=boost[:,:,None]+params["brightness"]*.32
            c=(c-.5)*(1+params["contrast"]*.75)+.5
            if params["saturation"]:
                gray=(c@np.array([.2126,.7152,.0722],dtype=np.float32))[:,:,None]
                c=gray+(c-gray)*(1+params["saturation"])
            warm=params["temperature"]*.19
            c*=np.array([1+warm,1,1-warm],dtype=np.float32)
            np.clip(c,0,1,out=c)
            if sharp:
                c+=sharp*(c-_soften(c,1))
            if rad:
                c=c*(1-params["blur"])+_soften(c,rad)*params["blur"]
            b[y:end,:,:3]=(np.clip(c[y-lo:end-lo],0,1)*255+.5).astype(np.uint8)
    if scale>1:
        rgb=rgb.scaled(rgb.width()*scale,rgb.height()*scale,
            Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    if rgb.isNull():
        raise ValueError("보정 이미지를 만들지 못했습니다.")
    return rgb

class ImageAdjustPanel(QScrollArea):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("dasketchImageAdjustPanel")
        self.setMinimumWidth(242)
        self.setMaximumWidth(285)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        content=QWidget()
        content.setObjectName("resultAdjustmentContent")
        content.setStyleSheet("""
            QWidget#resultAdjustmentContent {background:#20262b; color:#eff2f3;}
            QWidget#resultAdjustmentContent QLabel, QWidget#resultAdjustmentContent QCheckBox {color:#eff2f3;}
            QWidget#resultAdjustmentContent QPushButton {background:#363e46; color:#f4f5f6; border:1px solid #48505a; border-radius:5px; padding:5px;}
            QWidget#resultAdjustmentContent QPushButton:checked {background:#405626; border-color:#a7ce69;}
            QWidget#resultAdjustmentContent QPushButton:disabled {color:#879099; background:#2b3136;}
            QWidget#resultAdjustmentContent QSlider::groove:horizontal {height:3px; background:#535b60; border-radius:1px;}
            QWidget#resultAdjustmentContent QSlider::handle:horizontal {width:11px; margin:-4px 0; background:#e4f0b7; border:1px solid #a9c978; border-radius:5px;}
        """)
        self.setWidget(content)
        lay=QVBoxLayout(content)
        lay.setContentsMargins(12,12,12,12)
        lay.setSpacing(8)
        row=QHBoxLayout()
        title=QLabel("이미지 보정")
        title.setStyleSheet("font-weight:bold;")
        row.addWidget(title)
        row.addStretch()
        self.reset_button=QPushButton("초기화")
        row.addWidget(self.reset_button)
        lay.addLayout(row)
        grid=QGridLayout()
        grid.setColumnStretch(1,1)
        for col,v in enumerate(["항목","","값"]):
            label=QLabel(v)
            if v: grid.addWidget(label,0,col)
        self.sliders={}
        for i,(key,label,minimum) in enumerate(CONTROLS,1):
            caption=QLabel(label)
            slider=QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(label)
            slider.setRange(minimum,100)
            slider.setValue(0)
            number=QLabel("0")
            number.setMinimumWidth(32)
            number.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            slider.valueChanged.connect(lambda v,n=number:n.setText(str(v)))
            self.sliders[key]=slider
            for col,widget in enumerate((caption,slider,number)):
                grid.addWidget(widget,i,col)
        lay.addLayout(grid)
        lay.addSpacing(4)
        lay.addWidget(QLabel("크기 확대"))
        line=QHBoxLayout()
        self.scales=QButtonGroup(self)
        self.scale_buttons={}
        for factor in (1,2,4):
            b=QPushButton(f"{factor}×")
            b.setCheckable(True)
            self.scales.addButton(b,factor)
            self.scale_buttons[factor]=b
            line.addWidget(b)
        self.scale_buttons[1].setChecked(True)
        lay.addLayout(line)
        self.detail=QCheckBox("디테일 강조")
        lay.addWidget(self.detail)
        self.output=QLabel("출력: 결과 없음")
        lay.addWidget(self.output)
        self.save=QPushButton("보정본 저장")
        self.folder=QPushButton("결과 폴더 열기")
        lay.addWidget(self.save)
        lay.addWidget(self.folder)
        lay.addStretch()
        self.reset_button.clicked.connect(self.reset)
        self.setEnabled(False)

    def values(self):
        return {k:q.value() for k,q in self.sliders.items()}

    def scale_factor(self):
        return self.scales.checkedId()

    def altered(self):
        return any(self.values().values()) or self.scale_factor()!=1 or self.detail.isChecked()

    def reset(self):
        for slider in self.sliders.values():
            slider.setValue(0)
        self.scale_buttons[1].click()
        self.detail.setChecked(False)

    def set_image(self, image):
        self.setEnabled(True)
        for n,b in self.scale_buttons.items():
            supported=allowed_scale(image,n)
            b.setEnabled(supported)
            b.setToolTip("로컬 크기 확대" if supported else "최대 크기 제한을 초과합니다.")
        n=self.scale_factor()
        self.output.setText(f"출력: {image.width()*n:,} × {image.height()*n:,} px")