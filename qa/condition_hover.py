"""离屏悬停测试。只替换光标位置的读取，不移动真实鼠标。"""
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qa.hud_resolution import cases, check_safe, screen
from qa.hud4k_qa import QApplication, offscreen_island, QPoint, QRect, Qt


def main():
    app = QApplication(["condition-hover"])
    island = offscreen_island()
    tasks = cases()[-1]
    checks = 0
    with patch("island.QCursor") as cursor, patch.object(QApplication,"screenAt",return_value=None), \
            patch.object(QApplication,"screens") as screens:
        for w,h in ((320,180),(800,600),(1366,768),(1920,1080),(3840,2160),(1080,1920)):
            for dpi in (96,120,144,192):
                for dead in (False,True):
                    bounds = QRect(-w,20,w,h)
                    display = screen(bounds,dpi)
                    screens.return_value = [display]
                    island.locate(display)
                    island.render_view(dict(tasks,dead=dead))
                    assert island.follow(bounds)
                    cursor.pos.return_value = QPoint(100,100)
                    island.show()
                    island.lock(True,force=True)
                    app.processEvents()
                    island.grab()
                    assert island.condition_timer.isActive()
                    assert len(island.condition_areas)==3
                    for area,name in island.condition_areas:
                        cursor.pos.return_value = island.mapToGlobal((area.center()*island.factor).toPoint())
                        island.check_condition()
                        tip = island.condition_tip
                        assert tip and tip.isVisible() and tip.title==name
                        assert tip.body.text()==tasks["conditions"][name] and tip.body.lineCount()>0
                        assert tip.windowFlags() & Qt.WindowTransparentForInput
                        assert tip.windowFlags() & Qt.WindowDoesNotAcceptFocus
                        assert bounds.contains(tip.geometry()), (bounds,tip.geometry())
                        assert not tip.geometry().contains(cursor.pos.return_value)
                        check_safe(bounds,tip.geometry(),island.view)
                        assert not tip.grab().isNull()
                        checks += 1
                    cursor.pos.return_value = island.mapToGlobal(QPoint(3,3))
                    island.check_condition()
                    assert not tip.isVisible()
                    cursor.pos.return_value = island.mapToGlobal((area.center()*island.factor).toPoint())
                    island.check_condition()
                    assert tip.isVisible()
                    island.render_view(cases()[1])
                    assert not tip.isVisible() and not island.condition_timer.isActive()
                    island.render_view(tasks)
                    island.grab()
                    island.check_condition()
                    assert tip.isVisible()
                    island.hide()
                    assert not tip.isVisible() and not island.condition_timer.isActive()
    print(f"{checks} 次悬停检查通过，包含高胜率、换牌、移开、穿透、阵亡、隐藏和负坐标屏幕。")


if __name__=="__main__":
    main()
