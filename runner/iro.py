# -*- coding: utf-8 -*-
"""新しい声（Irodori-TTS v5 の軽い版）で合成する。2026-12-25 nordw が聴き比べで決定。

★CPUで動く irodori-cpu を「常駐」で1つだけ立ち上げ、JSONを1行ずつやり取りする
  （コーナーごとに立ち上げ直すと、1.6GBのモデルを毎回読む）。
★ここが転んでも番組は止めない。呼び元（tts.synth）が、いままでの声に切り替える。
★声の見本は assets/ref/irodori/*.wav（R2）。公開リポジトリには置かない。
学習・声の素材: あみたろの声素材工房（https://amitaro.net/）
"""
import atexit
import base64
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFS = ROOT / "assets" / "ref" / "irodori"
BIN = Path.home() / ".local" / "bin" / "irodori-cpu"
BASE = "irodori-tts-v5-mf"                 # 素のモデル。下の KOZUE が使えない時の控え
# ★あみたろさんの喋り(06・02・04)を覚えさせた差分を、半分の強さで BASE に足したもの（12/25 nordw「３」）。
#   ぜんぶ足すと言葉が崩れやすい（聞き違い 3.2%→半分なら2.5%）。R2の runtime/irodori から取ってくる
KOZUE = Path.home() / ".cache" / "kozue" / "kozue-mfl05-v1-Q8_0.gguf"
STEPS = {str(KOZUE): 8}                    # 仕上げの回数。BASE は既定の4のまま
TAKES = 3                                  # 段落ごとに喋らせる回数の上限。一番言えている回を使う
GOOD = 0.0                                 # 聞き違いがこれ以下なら、そこでやめる
BUDGET = {"mail": 40}                      # 2回目からの喋り直しに使ってよい秒数（コーナーごと）
BUDGET_DEFAULT = 150
STYLE = "明るく親しみやすい、朝のラジオのおしゃべり。となりの人に話しかけるように、テンポよく、語尾は短く切る。"
TAG_DEFAULT = "[warm, conversational]"
TAG = {"talk1": "[cheerful, animated]", "news": "[amused, conversational]",
       "uranai": "[playful, conversational]", "ending": "[gentle, warm]"}
CHUNK = 130          # 1回に読ませる字数の上限。段落の中だけで詰める
GAP = 0.5            # 段落と段落のあいだの無音（秒）
WAIT = 240           # 1回の返事を待つ上限（秒）。黙り込んだら止めて、いままでの声へ

_proc = None
_model = None
_kiku_ng = False


def split(text: str) -> list[str]:
    """空行で段落に分け、長い段落は文の切れ目で CHUNK 字以内に分ける。"""
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        cur = ""
        for s in re.findall(r"[^。！？\n]+[。！？]*[」』]*|[。！？」』]+", para):
            s = s.strip()
            if cur and len(cur + s) > CHUNK:
                out.append(cur)
                cur = ""
            cur += s
        if cur:
            out.append(cur)
    return out


def _close():
    global _proc
    p, _proc = _proc, None
    if p and p.poll() is None:
        p.kill()


def _read(p) -> dict:
    """1行読む。WAIT 秒だまっていたら常駐を止める（読みは空になり、下で例外になる）。"""
    t = threading.Timer(WAIT, p.kill)
    t.start()
    try:
        line = p.stdout.readline()
    finally:
        t.cancel()
    if not line:
        raise RuntimeError("irodori-cpu が返事をしない／落ちた")
    return json.loads(line)


def _worker():
    global _proc
    if _proc and _proc.poll() is None:
        return _proc
    refs = sorted(REFS.glob("*.wav"))
    if not refs or not BIN.exists():
        raise RuntimeError(f"新しい声の準備が無い: 見本{len(refs)}本 本体{'あり' if BIN.exists() else 'なし'}")
    last = None
    for model in ([str(KOZUE)] if KOZUE.exists() else []) + [BASE]:
        try:
            _start(model, refs)
            break
        except Exception as e:
            last = e
            _close()
            print(f"  ⚠ {model} が立ち上がらない: {type(e).__name__}: {e}", file=sys.stderr)
    else:
        raise last
    if _model == BASE:
        print("::warning title=★学習させた声が使えなかった::学習なしの新しい声で作る", flush=True)
    return _proc


def _start(model: str, refs: list) -> None:
    global _proc, _model
    voice = Path(tempfile.gettempdir()) / "kozue.voice.gguf"
    if not voice.exists():
        subprocess.run([str(BIN), "voice", "--model", model, *map(str, refs), str(voice)],
                       check=True, timeout=WAIT)
    _proc = subprocess.Popen([str(BIN), "worker", model, "--add-voice", f"kozue={voice}"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, encoding="utf-8", bufsize=1)
    atexit.register(_close)
    m = _read(_proc)
    if m.get("type") != "ready":
        raise RuntimeError(f"irodori-cpu が準備できない: {str(m)[:300]}")
    _model = model


def _say(text: str, corner: str, seed: int) -> tuple[bytes, int]:
    p = _worker()
    req = {"type": "synthesize", "id": corner or "x", "voice": "kozue", "seed": seed,
           "text": TAG.get(corner, TAG_DEFAULT) + text, "instructions": STYLE}
    if _model in STEPS:
        req["steps"] = STEPS[_model]
    p.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
    p.stdin.flush()
    pcm, sr = b"", 48000
    while True:
        m = _read(p)
        if m.get("pcm"):
            pcm += base64.b64decode(m["pcm"])
        sr = m.get("sample_rate", sr)
        if m["type"] == "end":
            break
        if m["type"] in ("error", "fatal"):
            raise RuntimeError(f"irodori-cpu: {str(m)[:300]}")
    if len(pcm) / 2 / sr < len(text) / 14:      # 普段は1秒7〜8字。倍も速いなら途中で切れている
        raise RuntimeError(f"声が短すぎる: {len(text)}字で{len(pcm) / 2 / sr:.1f}秒")
    return pcm, sr


def _best(text: str, corner: str, seed: int, until: float) -> tuple[bytes, int]:
    """何回か喋らせて、一番言えている回を返す。聞き取りが使えなければ1回目をそのまま使う。"""
    global _kiku_ng
    first = _say(text, corner, seed)
    if _kiku_ng:
        return first
    try:
        import numpy as np
        from runner import kiku, nobi
        want, got, log = kiku.yomi(text), None, []
        for k in range(TAKES):
            if k and time.time() > until:
                break
            pcm, sr = first if k == 0 else _say(text, corner, seed + 100 * k)
            x = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
            d = kiku.diff(want, kiku.kana(x, sr))
            stretched = nobi.longest(x, sr)[0] >= nobi.LIMIT
            log.append(f"{d:.3f}{'伸' if stretched else ''}")
            if got is None or (stretched, d) < got[0]:
                got = (stretched, d), (pcm, sr), k + 1
            if got[0] <= (False, GOOD):
                break
        print(f"    聞き比べ {' '.join(log)} → {got[2]}回目  {text[:18]}", flush=True)
        return got[1]
    except Exception as e:
        # 2回目以降の合成がこけた時も、1回目は出来ている。番組は止めない
        # 道具が立ち上がらない・合成が落ちた時だけ、この回の残りも聞き比べをやめる。1段落だけの失敗なら次は試す
        _kiku_ng = "runner.kiku" not in sys.modules or sys.modules["runner.kiku"]._m is None or _proc is None or _proc.poll() is not None
        print(f"::warning title=★言えているかの聞き比べが使えなかった::{type(e).__name__}: {e}", flush=True)
        if _proc is None or _proc.poll() is not None:
            _close()
        return first


def synth(text: str, out_path: str, corner: str, seed: int) -> None:
    """読み直し済みの text を out_path（wav）へ。失敗は例外で返す。"""
    try:
        until = time.time() + BUDGET.get(corner, BUDGET_DEFAULT)
        got = [_best(t, corner, seed, until) for t in split(text)]
    except Exception:
        _close()                               # 半端な返事を次のコーナーに混ぜない
        raise
    if not got:
        raise RuntimeError("読む文が無い")
    sr = got[0][1]
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((b"\0\0" * int(sr * GAP)).join(g[0] for g in got))


def _test():
    t = "おはよう。「はいよ」って言ったの。\n次の行よ！\n\n" + "とても長い文です。" * 30
    s = split(t)
    assert s[0] == "おはよう。「はいよ」って言ったの。次の行よ！", s[0]
    assert all(len(x) <= CHUNK for x in s) and len(s) == 4, [len(x) for x in s]
    f = lambda x: re.sub(r"\s", "", x)
    assert f("".join(s)) == f(t), "分けたら字が落ちた"
    print("★iro: 通った")


if __name__ == "__main__":
    _test()
