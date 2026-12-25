# -*- coding: utf-8 -*-
"""今日の台本を、声→伸びの検査→BGM→mp3 まで通す試し（.github/workflows/voice-test.yml から呼ぶ）。

★納品しない（out_test/ に置くだけ。R2へは書かない）。
1. 新しい声で全コーナー  2. わざと新しい声を使えなくして、いままでの声に切り替わるか
"""
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from runner import build, iro, tts              # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("voice_test")
segs = build.v1.parse_segments(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert len(segs) >= 7, [n for n, _ in segs]

a = ROOT / "out_test" / "new"
a.mkdir(parents=True, exist_ok=True)
t = time.time()
made, failed = build.synth_segments(segs, a, log)
print(f"★新しい声: {len(made)}本 失敗{failed} {time.time() - t:.0f}秒", flush=True)
ok = len(made) == len(segs) and not failed and not tts._iro_ng

iro._close()
iro.BIN = Path("/nonexistent")                  # ここから、わざと使えなくする
b = ROOT / "out_test" / "old"
b.mkdir(parents=True, exist_ok=True)
t = time.time()
made, failed = build.synth_segments(segs, b, log, only="traffic")
print(f"★切り替え: {len(made)}本 失敗{failed} 切り替わった={tts._iro_ng} {time.time() - t:.0f}秒", flush=True)
raise SystemExit(0 if ok and len(made) == 1 and not failed and tts._iro_ng else 1)
