"""在用户对局期间用离线大厅夹具检查原生 Qt 窗口，不开启另一份客户端或 OCR 轮询。"""
from pathlib import Path
import sys
from unittest.mock import patch

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))

import main
import monitor
import check_ui

if __name__=="__main__":
    check_ui.ROOT=root/"scratch"/"decision-offline"
    check_ui.ROOT.mkdir(parents=True,exist_ok=True)
    sys.argv=["main.py","--check"]
    with patch.object(monitor.Monitor,"_client",lambda self: None), \
         patch.object(monitor.Monitor,"_ocr",lambda self: None), \
         patch.object(monitor.Monitor,"_fast_shop",lambda self: None):
        raise SystemExit(main.main())
