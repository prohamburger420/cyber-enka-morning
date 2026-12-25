# -*- coding: utf-8 -*-
"""新しい声の速さを本番の機械で測る（.github/workflows/voice-test.yml から呼ぶ）。"""
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from runner import iro              # noqa: E402
from v2 import yomi                 # noqa: E402

T = {"talk1": """元気がでる言葉っていうと、あたしは、うちの母の「じょうとう、じょうとう」を思いだすの。
子どもの頃、習字で字が大きくなりすぎて、紙からはみだしたことがあってね。しょんぼり持って帰ったら、母がひと目見て「元気があってじょうとう」って笑って、そのまま壁に貼ったのよ。

一曲目は、とおの・とわで「はらりひらり」。この曲名、声にだしてみて。はらりひらり。ほら、肩の力がふっと抜けるでしょ。
それでは聴いてください——「はらりひらり」""",
     "traffic": """バスガイド時代に、瀬戸内の島めぐりで渋滞にはまって、予定がすっかり狂ったことがあってね。用意していた話を使い切っちゃったから、窓から見える島に、お客さんと勝手に名前をつけることにしたの。

道路や電車の最新の状況は、各社の公式の情報で確認してね。"""}
t0 = time.time()
iro._worker()
print(f"準備 {time.time() - t0:.0f}秒", flush=True)
voice = spent = 0.0
for k, t in T.items():
    a = time.time()
    iro.synth(yomi.fix(t, kakko=True), f"out/{k}.wav", k, 1)
    with wave.open(f"out/{k}.wav") as w:
        d = w.getnframes() / w.getframerate()
    voice, spent = voice + d, spent + time.time() - a
    print(f"{k} {d:.1f}秒の声を {time.time() - a:.1f}秒で", flush=True)
print(f"実時間の {voice / spent:.2f}倍")
