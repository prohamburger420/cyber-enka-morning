# -*- coding: utf-8 -*-
"""声の伸びっぱなしを見つける（2026-12-25）。

★きっかけ: 12/25 のエンディングで「口に出すと元気が出る言葉ああああああ」と2秒伸びて放送に乗った。
  台本は正しく、合成（GPT-SoVITS）が同じ音を出し続けた失敗。字/秒の番人（>8）は速すぎだけを見ていて、
  伸びは全体の平均に埋もれて分からなかった（5.7字/秒＝正常の範囲）。
★見かた: 声が出ていて、音色（口の形）が変わらないまま続く長さを測る。普通の喋りは長くても0.5秒ほど。
"""
import numpy as np

LIMIT = 0.9      # 秒。これ以上同じ響きが続いたら失敗とみなす


def longest(x, sr: int) -> tuple[float, float]:
    """(いちばん長い伸びの秒数, 始まりの秒)。x はモノラルかステレオの波形。"""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if np.abs(x).max(initial=0) > 2:           # int16 で来ても同じに扱う
        x = x / 32768.0
    hop, n = int(sr * 0.02), int(sr * 0.05)
    if len(x) < n * 3:
        return 0.0, 0.0
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    p = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    # 200〜4000Hz を対数の幅で14に分けた、おおまかな音色。声の高さの揺れには鈍くしてある
    edge = np.geomspace(200, 4000, 15)
    b = np.stack([p[:, (f >= a) & (f < c)].sum(1) for a, c in zip(edge, edge[1:])], 1)
    e = b.sum(1)
    loud = e > np.percentile(e, 95) * 0.03
    db = 10 * np.log10(b / (e[:, None] + 1e-12) + 1e-4)
    k = 5                                       # 0.1秒前と比べる
    same = np.zeros(len(db), bool)
    same[k:] = np.abs(db[k:] - db[:-k]).mean(1) < 3.5
    ok, best, at, run, miss = same & loud, 0, 0, 0, 0
    for i, o in enumerate(ok):
        if o:
            run, miss = run + 1 + miss, 0
            if run > best:
                best, at = run, i - run + 1
        elif run and miss < 2 and loud[i]:      # 一瞬の揺れは続きとみなす
            miss += 1
        else:
            run = miss = 0
    return (best + k) * 0.02 if best else 0.0, max(0, at - k) * 0.02


def _test() -> None:
    sr = 16000
    t = np.arange(sr * 2) / sr

    def voice(f1, f2, m):                       # 倍音の山が f1,f2 にある声もどき
        return sum(np.exp(-min(abs(h * 220 - f1), abs(h * 220 - f2)) / 150) * np.sin(2 * np.pi * h * 220 * t[:m])
                   for h in range(1, 18))
    talk = np.concatenate([voice(a, b, sr // 8) for a, b in [(300, 2300), (800, 1200), (500, 900), (450, 1900)] * 4])
    assert longest(talk, sr)[0] < LIMIT, longest(talk, sr)
    s, at = longest(np.concatenate([talk, voice(800, 1200, sr * 3 // 2), talk]), sr)
    assert s > LIMIT and abs(at - 2) < 0.3, (s, at)
    print("nobi OK")


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        _test()
    else:
        import soundfile as sf
        for a in sys.argv[1:]:
            d, sr = sf.read(a)
            print(a, "%.2f秒 @%.1f" % longest(d, sr))
