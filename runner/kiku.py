# -*- coding: utf-8 -*-
"""声が台本どおりに言えているかを、かなで聞き比べる（2026-12-25）。

★きっかけ: 新しい声は喋らせるたびに出来がばらつき、「おたより」が「おたり」になる回がある（nordw耳判定）。
  書き方を変えても直らなかった。3回喋らせて一番言えている回を選ぶと、聞き違いが半分以下になった。
★文の読みは chibi-yomi、聞き取りは chibi-asr（どちらも simulacra-inc、Apache-2.0）。
★0にはならない: chibi-yomi 自身の読み違い（「おまんじゅう島」→トウ）が、どの回にも同じだけ乗る。
  だから**合否には使わず、同じ文の回どうしを比べるためだけに使う**。
"""
import difflib
import re

RATE = 16000
_m = None
_V = {}
for _row, _v in (("アカサタナハマヤラワガザダバパャァ", "ア"), ("イキシチニヒミリギジビピィ", "イ"),
                 ("ウクスツヌフムユルグズブプュゥヴ", "ウ"), ("エケセテネヘメレゲゼデベペェ", "エ"),
                 ("オコソトノホモヨロゴゾドボポョォ", "オ")):
    _V.update(dict.fromkeys(_row, _v))


def _load():
    global _m
    if _m is None:
        import chibi_asr
        import chibi_yomi
        from huggingface_hub import snapshot_download as sd
        want = ["model.safetensors", "config.json"]
        rec = chibi_asr.load(sd("simulacra-inc/chibi-asr", allow_patterns=want,
                                revision="bee9f64dd4298ae1edae0ddcab22ff058512387f"))
        rd = chibi_yomi.load(sd("simulacra-inc/chibi-yomi", allow_patterns=want,
                                revision="d76d99c3c193db5bdd3086cb1723e80fb70749fd"))
        rd.set_dictionary(chibi_yomi.WORDS)
        _m = rec, rd
    return _m


def norm(s: str) -> str:
    """カタカナだけ残し、のばす音の書き方をそろえる（ー・オウ・エイ）。"""
    out = ""
    for c in re.sub("[^ァ-ヴー]", "", s).translate(str.maketrans("ヲヅヂ", "オズジ")):
        p = _V.get(out[-1:])
        if p and (c == "ー" or (c == "ウ" and p == "オ") or (c == "イ" and p == "エ")):
            c = p
        out += c
    return out


def sentences(text: str) -> list[str]:
    """読む文だけ。「…。」の閉じカッコだけが余ると chibi-yomi が NothingToRead で落ちる（12/25 実測）。"""
    return [s for s in re.findall(r"[^。！？\n]+[。！？]*", text) if re.search(r"[^\W_]", s)]


def yomi(text: str) -> str:
    rd = _load()[1]
    return norm("".join(rd.read(s).tokens for s in sentences(text)))


def kana(x, sr: int) -> str:
    """波形（モノラル）を聞き取ってかなに。15秒をこえたら声の切れ目で分ける。"""
    import librosa
    import numpy as np
    y = librosa.resample(np.asarray(x, dtype="float32"), orig_sr=sr, target_sr=RATE)
    parts = []
    for a, b in librosa.effects.split(y, top_db=40):
        if parts and b - parts[-1][0] < 15 * RATE:
            parts[-1][1] = b
        else:
            parts.append([a, b])
    pad = np.zeros(RATE // 10, dtype="float32")
    rec = _load()[0]
    return norm("".join(rec.recognize(np.r_[pad, y[max(0, a - 1600):b + 1600], pad]).kana for a, b in parts))


def diff(want: str, got: str) -> float:
    """聞き違えた字の割合（0＝ぴったり）。"""
    n = sum(max(b - a, q - p) for op, a, b, p, q
            in difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes() if op != "equal")
    return n / max(1, len(want))


def _test():
    assert norm("キョ'ーノ/オタヨリ_テーマワ") == norm("キョウノオタヨリテエマワ") == "キョオノオタヨリテエマワ"
    assert diff("オタヨリ", "オタヨリ") == 0 and diff("オタヨリ", "オタリ") == .25
    assert sentences("「言葉よ。」って言ったの。\n「はい。」\n——。") == ["「言葉よ。", "」って言ったの。", "「はい。"]
    print("★kiku: 通った")


if __name__ == "__main__":
    _test()
