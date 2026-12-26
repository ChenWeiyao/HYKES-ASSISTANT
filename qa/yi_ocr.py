"""用 4K 合成的三张标题与同列正文复测 Windows 中文识别。"""
import json
import os
import subprocess
from card_sweep import ROOT, CACHE, read, Fixture, QApplication, QFontDatabase, Path
from ocr_4k import QBuffer,QIODevice,QImage,QPainter,QColor,QFont,Qt,QRect,base64
from ocr import _text_rows,_compile
app=QApplication([])
QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/"msyhbd.ttc"))
names = [r['name'] for r in read(CACHE/'dictionary-0.json')['catalog']]
cases=[]
with subprocess.Popen([str(_compile()),"--fixture-review"], stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
 f=Fixture(proc)
 for pos in [0,1,2]:
  for mode,body in [('speed','参与击杀后获得持续4秒的'),('rocket','将一个召唤师技能替换为'),('missing','')]:
   pic=QImage(3196,648,QImage.Format_RGB32)
   pic.fill(QColor('#05161c'))
   p=QPainter(pic)
   font=QFont('Microsoft YaHei')
   font.setBold(True)
   font.setPixelSize(40)
   p.setFont(font)
   p.setPen(QColor('#efe5cd'))
   xs=[862,1598,2334]
   labels=['惊惧','升级：无尽之刃']
   labels.insert(pos,'罪恶快感')
   for x,n in zip(xs,labels):
    p.drawText(QRect(x-290,141,580,70),Qt.AlignCenter,n)
   font.setPixelSize(31)
   p.setFont(font)
   p.drawText(QRect(xs[pos]-290,254,580,66),Qt.AlignCenter,body)
   p.end()
   buf=QBuffer()
   buf.open(QIODevice.WriteOnly)
   pic.save(buf,"PNG")
   raw=f.exchange(base64.b64encode(bytes(buf.data()))+b"\n")
   got=f._choices(raw,names)
   expected=labels.copy()
   if mode=='rocket': expected[pos]+='！'
   if mode=='missing':expected[pos]=''
   ok=f.choice_slots==tuple(expected) and bool(f.ambiguous_slot)==(mode=='missing')
   print(pos,mode,ok, f.choice_slots)
   cases.append(dict(slot=pos,body=mode,passed=ok,read=f.choice_slots,ambiguous=f.ambiguous_slot))
   if not ok: print([s for s in _text_rows(raw.removeprefix('\x02'),min_height=5)])
 proc.stdin.close()
(ROOT/'reports'/'yi-ocr.json').write_text(json.dumps(dict(synthetic=True,cases=cases),ensure_ascii=False,indent=2),encoding="utf8")
assert all(case["passed"] for case in cases)
