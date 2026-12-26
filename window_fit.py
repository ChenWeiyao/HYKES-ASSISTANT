"""按屏幕实际工作区约束桌面窗口，所有尺寸使用物理像素。"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget,QVBoxLayout,QScrollArea


def limits(screen):
    dpi=max(.9,screen.logicalDotsPerInch()/96)
    if not hasattr(screen,"availableGeometry"):
        return 10000,10000,min(dpi,1.65)
    rect=screen.availableGeometry()
    # 预留左右边框、标题栏和上下留白。工作区已经扣除任务栏。
    w=max(1,rect.width()-min(round(40*dpi),round(rect.width()*.06)))
    h=max(1,rect.height()-min(round(72*dpi),round(rect.height()*.23)))
    return w,h,min(dpi,1.65)


def panel_scale(screen):
    w,h,dpi=limits(screen)
    return max(.66,min(dpi,w/460,max(.66,min(.8,h/278),h/406)))


class FormScroll(QScrollArea):
    def focusNextPrevChild(self, forward):
        changed = super().focusNextPrevChild(forward)
        self.show_field()
        return changed

    def show_field(self):
        field = self.focusWidget()
        if field and self.widget().isAncestorOf(field):
            mid = field.mapTo(self.widget(),field.rect().center())
            self.ensureVisible(mid.x(), mid.y(),
                               min(field.width()//2+3,self.viewport().width()//2),
                               min(field.height()//2+3,self.viewport().height()//2))

    def showEvent(self,event):
        super().showEvent(event)
        self.show_field()


def fit_dialog(dialog,screen):
    w,h,dpi=limits(screen)
    dialog.ensurePolished()
    height=dialog.layout().sizeHint().height()
    if height<=h and dialog.width()<=w:
        return
    # 小屏避免字号无限缩小。输入框获取焦点时滚动区会自动跟随。
    pane=QWidget()
    pane.setLayout(dialog.layout())
    pane.setMinimumHeight(height)
    scroll=FormScroll(dialog)
    scroll.setFrameShape(QScrollArea.NoFrame)
    scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget {background:#f6f8fc;}")
    scroll.setWidgetResizable(True)
    scroll.setWidget(pane)
    shell=QVBoxLayout(dialog)
    shell.setContentsMargins(0,0,0,0)
    shell.addWidget(scroll)
    dialog.setFixedWidth(min(w,dialog.width()+round(20*dpi)))
    dialog.setFixedHeight(h)
    scroll.setFocusPolicy(Qt.NoFocus)
