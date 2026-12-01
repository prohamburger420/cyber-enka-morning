# -*- coding: utf-8 -*-
"""おたよりをくれた人を覚えておく（2026-12-02 nordw「もっとこずえの人間らしさをあげたい」）。

★「○○さん、先週は面接だって書いてくれてたわよね」と言えるように、
  パスBで受け取ったおたより（選別を通ったもの）を、名前ごとに貯める。
  次にその人が書いてきたら、前回の分をプロンプトに添える。

★貯めるのは**本物のチャットだけ**。chat_live.json が無い回は fake_chat.json（試作用の作り物）に
  倒れるので、そのときは書かない（作り物の人を「常連」にしない）。
★置き場は state/（R2の非公開バケット）。公開リポジトリには入らない。
★ここで落ちても番組は止めない。
"""
import datetime
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
LEDGER = BASE / "state" / "listeners.json"
KEEP_DAYS = 90
KEEP_PER_PERSON = 5


def _read(p: Path) -> dict:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return {}


def past_for(kept: list[dict], day: datetime.date, path: Path = LEDGER) -> dict:
    """今日のおたよりの送り主のうち、前にも書いてくれた人の前回分（今日より前の最新2件）。"""
    led = _read(path)
    today = day.isoformat()
    out = {}
    for m in kept:
        rows = [r for r in led.get(m.get("author", ""), []) if r["date"] < today]
        if rows:
            out[m["author"]] = rows[-2:]
    return out


def save(kept: list[dict], day: datetime.date, theme: str, path: Path = LEDGER, log=None) -> bool:
    """同じ日・同じ文は二重に積まない（6・7・8時で同じ人が同じ文を書くことはまずないが、念のため）。"""
    try:
        led = _read(path)
        d = day.isoformat()
        for m in kept:
            a, t = m.get("author", ""), m.get("text", "")
            if not a or not t:
                continue
            rows = led.setdefault(a, [])
            if not any(r["date"] == d and r["text"] == t for r in rows):
                rows.append({"date": d, "theme": m.get("theme") or theme, "text": t})
            led[a] = rows[-KEEP_PER_PERSON:]
        cut = (day - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        led = {a: rs for a, rs in led.items() if rs and rs[-1]["date"] >= cut}
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
        return True
    except Exception as e:
        if log:
            log.warning("おたより帳に書けなかった（放送は続ける）: %s", e)
        return False


def render(m: dict, past: dict) -> str:
    """プロンプトのおたより1行。前回分があれば添える。"""
    line = f"- {m['author']}さん: {m['text']}"
    for r in past.get(m["author"], []):
        line += f"\n    （前に書いてくれたこと {r['date']}・テーマ「{r['theme']}」: {r['text']}）"
    return line


def _test() -> None:
    import tempfile
    d = datetime.date(2026, 12, 3)
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "l.json"
        assert save([{"author": "たけ", "text": "面接です"}], d, "T", path=p)
        assert save([{"author": "たけ", "text": "面接です"}], d, "T", path=p)   # 二重に積まない
        assert len(_read(p)["たけ"]) == 1
        nxt = d + datetime.timedelta(days=7)
        past = past_for([{"author": "たけ", "text": "受かった"}, {"author": "新顔", "text": "x"}], nxt, path=p)
        assert list(past) == ["たけ"]
        assert past_for([{"author": "たけ", "text": "x"}], d, path=p) == {}       # 当日分は前回にしない
        r = render({"author": "たけ", "text": "受かった"}, past)
        assert "面接です" in r and "2026-12-03" in r
    print("listeners OK")


if __name__ == "__main__":
    _test()
