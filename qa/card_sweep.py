"""无屏幕采样的 4K 合成标题逐项复读检查。"""
import json
import os
from pathlib import Path
import subprocess

from ocr_4k import ROOT, QApplication, QFontDatabase, title_strip
from ocr import Scanner, _compile, _match
from stats import CACHE, read


class Fixture(Scanner):
    def __init__(self, child):
        super().__init__()
        self.process = child
        self.review = None

    def exchange(self, line):
        self.process.stdin.write(line)
        self.process.stdin.flush()
        response = self.process.stdout.readline()
        if not response or response.startswith(b"!"):
            raise RuntimeError(repr(response))
        return response.decode("utf8").rstrip("\r\n")

    def _read(self, command):
        assert command == b"done" or command.startswith((b"retry ", b"titles ", b"four"))
        out = self.exchange(command + b"\n")
        if command.startswith(b"retry "):
            self.review = out
        return out


def run():
    app = QApplication(["card-sweep"])
    QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/"msyhbd.ttc"))
    names = [r["name"] for r in read(CACHE/"dictionary-0.json")["catalog"]]
    samples = []
    with subprocess.Popen([str(_compile()),"--fixture-review"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        scanner = Fixture(proc)
        try:
            for size in (36,40):
                for name in names:
                    a,b = [s for s in ("杀戮时间到了","魔法飞弹","缩小射线") if s != name][:2]
                    labels = [a, name, b]
                    raw = scanner.exchange(title_strip("card",size,labels))
                    first = _match(raw.removeprefix("\x02").partition("\x01")[0], names)
                    scanner.review = None
                    got = scanner._choices(raw, names)
                    bad = any(known and known!=label for known,label in zip(scanner.choice_slots,labels))
                    samples.append(dict(title=name, size=size, initial=first==labels,
                                        reviewed=scanner.review is not None, passed=got==labels,
                                        incorrect=bad, detected=scanner.choice_slots[1]))
                print(size, sum(x["passed"] for x in samples),len(samples),flush=True)
        finally:
            proc.stdin.close()
    summary = dict(version=read(CACHE/"aramkit-0.json")["version"], synthetic=True,
                   cases=len(samples), **{k:sum(x[k] for x in samples)
                                         for k in ("initial","reviewed","passed","incorrect")})
    print(summary)
    print([(r["title"],r["size"]) for r in samples if not r["passed"]])
    (ROOT/"reports"/"4k-card-sweep.json").write_text(
        json.dumps(dict(summary=summary,samples=samples),ensure_ascii=False, indent=2), encoding="utf8")
    assert not summary["incorrect"]
    assert all(r["passed"] for r in samples if r["title"] in ("超负荷","秘术冲拳","台风","一起抱抱"))


if __name__ == "__main__":
    run()
