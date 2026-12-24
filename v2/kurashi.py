# -*- coding: utf-8 -*-
"""こずえの「いまの暮らし」と「今日の気分」（2026-12-02 nordw「もっとこずえの人間らしさをあげたい」）。

★今のこずえには「きのう」が無い。毎朝、思い出話をひとつ語って終わる。
  人間らしさの3案（暮らしが続く／リスナーを覚える／気分と小さい失敗）を nordw が全部採用。
  ここはそのうち2つ:
    続きもの … 小さな出来事を8日かけて進める。2日おきに1段ずつ（4段）。
    今日の気分 … 体調・気分・小さな失敗を日替わりで1つ。

★LLMに決めさせない（テーマ・交通の種と同じ規律）。自由に作らせると、いちばん出やすい話に寄る。
  日付から決めるので、台帳が無くても「前の段で話したこと」が分かる。
  ⚠ ただし前の段の日に放送が落ちていたら、聴き手は前の段を聞いていない。
    だからプロンプト側で「前の段は軽く振り返る」形にして、聞いていなくても通じるようにする。
"""
import datetime
import json
from pathlib import Path

V2 = Path(__file__).resolve().parent
START = datetime.date(2026, 12, 3)   # 続きものの1本目が始まる日
SPAN = 8                              # 1本の続きものが続く日数
STEP_DAYS = (0, 2, 4, 6)              # その中で触れる日（4段）


def _tbl() -> dict:
    return json.loads((V2 / "kurashi.json").read_text(encoding="utf-8"))


def tsuzuki(day: datetime.date) -> dict | None:
    """今日触れる続きもの。触れない日は None。"""
    n = (day - START).days
    if n < 0:
        return None
    threads = _tbl()["tsuzuki"]
    # ponytail: 本数×8日で一周して同じ話が戻る（8本で64日）。戻る前に本数を足すか、思い出帳に載せる
    th = threads[(n // SPAN) % len(threads)]
    off = n % SPAN
    if off not in STEP_DAYS:
        return None
    k = STEP_DAYS.index(off)
    # ★「何段目」は渡さない。「続きもの」「段」という言葉も使わない（2026-12-25）。
    #   渡した言葉がそのまま台詞になり「もう四段目に入ったところ」と放送で言った。
    return {"話題": th["話題"], "今回話すこと": th["段"][k], "前に話したこと": th["段"][:k]}


def kibun(day: datetime.date) -> str:
    xs = _tbl()["kibun"]
    return xs[(day.toordinal() * 5009) % len(xs)]


def _test() -> None:
    d = START
    assert tsuzuki(d - datetime.timedelta(days=1)) is None
    a = tsuzuki(d)
    assert a["前に話したこと"] == [] and "段" not in "".join(a), a
    assert tsuzuki(d + datetime.timedelta(days=1)) is None
    c = tsuzuki(d + datetime.timedelta(days=6))
    assert len(c["前に話したこと"]) == 3 and c["話題"] == a["話題"], c
    assert tsuzuki(d + datetime.timedelta(days=8))["話題"] != a["話題"]
    t = _tbl()
    assert all(len(x["段"]) == len(STEP_DAYS) for x in t["tsuzuki"])
    ks = {kibun(d + datetime.timedelta(days=i)) for i in range(len(t["kibun"]))}
    assert len(ks) == len(t["kibun"]), "気分が一周で全部出ない（素数と件数を見直す）"
    print("kurashi OK")


if __name__ == "__main__":
    _test()
