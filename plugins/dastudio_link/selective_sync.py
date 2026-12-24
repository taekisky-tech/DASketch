"""Category-aware CAD→Sketch synchronization with per-category applied state."""
from __future__ import annotations
from .engine_client import engine_call

CATEGORIES={"wall":"벽체","door":"문","window":"창","column":"기둥","floor":"바닥판","drawing":"2D 도면"}
ALL=frozenset(CATEGORIES)
def normalize(plan):
    return engine_call("normalize",{"plan":plan})

def status(old,approved,latest):
    return engine_call("selective_status",{"old":old,"approved":approved,"latest":latest})

def compose(applied,approved,latest,selected):
    return engine_call("selective_compose",{"applied":applied,"approved":approved,"latest":latest,"selected":sorted(set(selected))})

def checked_labels(keys):return ", ".join(CATEGORIES[k] for k in CATEGORIES if k in keys)

from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QCheckBox,QDialogButtonBox,QHBoxLayout,QPushButton
from PySide6.QtCore import Qt
class SelectiveDialog(QDialog):
    def __init__(self,states,chosen,parent=None):
        super().__init__(parent);self.setWindowTitle("DA Studio | 2D → 3D 선택 동기화");self.resize(430,340)
        self.setWindowModality(Qt.NonModal);self.setModal(False)
        layout=QVBoxLayout(self)
        text=QLabel("반영할 항목만 체크하세요. 체크하지 않은 문·창 등은 현재 3D 상태를 유지하고 나중에 동기화할 수 있습니다.")
        text.setWordWrap(True);layout.addWidget(text)
        self.boxes={}
        for key,label in CATEGORIES.items():
            st=states[key];label=f"{label}  ({st['count']}개)  "+("· 동기화 대기" if st["pending"] else "· 변경 없음")
            b=QCheckBox(label);b.setChecked(key in chosen);self.boxes[key]=b;layout.addWidget(b)
        tip=QLabel("문·창을 체크하면 인식된 후보를 반영하며 필요한 벽 개구부도 함께 갱신합니다. 벽이 맞지 않으면 다음 동기화로 보류합니다.")
        tip.setWordWrap(True);layout.addWidget(tip)
        row=QHBoxLayout();all_btn=QPushButton("전체 선택");none_btn=QPushButton("전체 해제")
        all_btn.clicked.connect(lambda:[b.setChecked(True) for b in self.boxes.values()])
        none_btn.clicked.connect(lambda:[b.setChecked(False) for b in self.boxes.values()])
        row.addWidget(all_btn);row.addWidget(none_btn);layout.addLayout(row)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText("선택 동기화");buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def chosen(self):return {k for k,b in self.boxes.items() if b.isChecked()}
