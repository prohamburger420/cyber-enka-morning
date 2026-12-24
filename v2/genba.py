# -*- coding: utf-8 -*-
"""おたよりを読む時に添える「局のデータ」（2026-12-25）。

★なぜ要るか：おたよりの台本（パスB）には、書き込みの文面とテーマしか渡していなかった。
  曲名だけの短い書き込みが多いのに、それが曲だと分からず、実際に放送で読み違えた:
    12/14「昭和の男だベンちゃんだ」→ 弁当の話 ／ 12/22「サイバー☆盆・盆」（その日の1曲目）→ 呪文
    12/19「電脳ゴリエは偽物か」→「偽物なんかじゃない」（設定ではニセモノ）
    12/07「遠藤とは」（遠野とわの打ち間違い）→ そのまま読んだ

★曲は800曲あるので全部は渡さない。書き込みに**曲名がそのまま入っている曲だけ**を渡す。
  歌手名は103組しかないので全部渡す（打ち間違いを直せるように）。
★ここで落ちても番組は止めない（空文字に倒す＝以前と同じ台本になる）。
"""
import json
import re
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def _find(name: str):
    for d in ("data", "assets"):
        p = BASE / d / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError(name)


def _n(s: str) -> str:
    """記号・空白・全角半角の差を消す（「サイバー⭐︎盆•盆♪」と「サイバー☆盆・盆」を同じにする）。"""
    s = re.sub(r"(.)ゝ", r"\1\1", unicodedata.normalize("NFKC", s or ""))   # すゝめ → すすめ
    return re.sub(r"[\W_]", "", s).lower().replace("想い", "思い")


def _keys(title: str, artist: str) -> tuple[str, set[str]]:
    """(曲名, 書き込みで使われそうな呼び方)。「倉本義男のヤバ寿司」「夢花火〜サイバー演歌抄」「ヤバ寿司2025」を
    「ヤバ寿司」「夢花火」でも引けるようにする。"""
    # 曲名のうしろに歌手名が付いているデータがある（「…ベンちゃんだ 金切みそら」）
    if artist and title.endswith(artist):
        title = title[:-len(artist)].strip() or title
    forms = {title, title.removeprefix(f"{artist}の")}
    forms |= {re.split(r"[〜～]|[\s　]+(?=サイバー|CYBER)", f)[0] for f in forms}
    forms |= {re.sub(r"\s*20\d\d$", "", f) for f in forms}
    return title, {k for k in map(_n, forms) if len(k) >= 2}


def songs_in(text: str, songs: list[dict]) -> list[tuple[str, list[str]]]:
    """1通の文に入っている曲。[(呼び方, ["『曲名』歌手"…])]。長い呼び方を優先し、最大3つ。
    同じ呼び方の曲が何曲もある時は、文に歌手名があればその人の曲だけにする。"""
    t, hit = _n(text), {}
    for s in songs:
        title, keys = _keys(s["title"], s["artist"])
        who = _n(s["artist"])
        named = bool(who) and who in t
        body = t.replace(who, "|") if named else t      # 歌手名の一部（「雷音」）を曲名と数えない
        # 2字の曲名（「遠雷」「節理」）は、歌手名も書いてある時だけ拾う
        k = max((k for k in keys if k in body and len(k) >= (2 if named else 3)), key=len, default="")
        if k:
            hit.setdefault(k, []).append((named, f"『{title}』{s['artist']}"))
    keys = sorted(hit, key=len, reverse=True)
    keys = [k for i, k in enumerate(keys) if not any(k in o for o in keys[:i])]
    out = []
    for k in keys[:3]:
        rows = [r for named, r in hit[k] if named] or [r for _, r in hit[k]]
        out.append((k, sorted(set(rows))[:4]))
    return out


def people_in(text: str, people: list[dict]) -> list[dict]:
    """文中に名前（1〜2字の打ち間違いまで）が出てくる人。"""
    t, out = _n(text), []
    for p in people:
        for nm in re.split(r"と(?=インカ)", p["name"]):
            k = _n(nm)
            if any(sum(a == b for a, b in zip(k, t[i:i + len(k)])) >= max(2, len(k) * 0.6)
                   for i in range(len(t) - len(k) + 1)):
                out.append(p)
                break
    return out


def render(msgs: list[dict], pack: dict, log=None) -> str:
    try:
        songs, world = _find("songs.json"), _find("world.json")
        ng = [x["name"] for x in world["_出してはいけない名前"]["名前"]]
        rows = ["# 局のデータ（書き込みを取り違えないための確認用。聞かれていない設定を披露しない）"]
        for i, k in enumerate(("song1", "song2"), 1):
            s = pack.get(k) or {}
            if s.get("title"):
                rows.append(f"- 今日の{i}曲目（もう流れた。紹介したのはこずえ自身）: 『{s['title']}』 {s['artist']}")
        text = "\n".join(m.get("text", "") for m in msgs)
        for m in msgs:
            for _, hits in songs_in(m.get("text", ""), songs):
                rows.append(f"- 書き込み「{m['text'][:40]}」には、局の曲名と同じ言葉がある: {'、'.join(hits)}")
        for p in people_in(text, [p for p in world["人物"] if p["name"] not in ng]):
            note = "／".join(str(p[k]) for k in ("役どころ", "説明") if p.get(k))
            # 型を作らない人の注意書きは、台本に関係ない内輪のメモなので添えない
            care = "" if p.get("★型を作らない") else p.get("取り扱い注意") or p.get("★★ラジオでの重大な注意") or ""
            care = "／".join(care) if isinstance(care, list) else str(care)
            rows.append(f"- {p['name']}: {note}" + (f"（書き方の注意: {care}）" if care else ""))
        rows.append("- 局の歌手名の一覧: " + "、".join(sorted({s["artist"] for s in songs if s["artist"]})))
        rows.append("- ★絶対に口に出さない名前: " + "、".join(ng))
        if log:
            log.info("局のデータ: %s", [r[:60] for r in rows[1:-2]])
        return "\n".join(rows) + "\n"
    except Exception as e:
        if log:
            log.warning("局のデータを添えられなかった（番組は続行）: %s", e)
        return ""


def _test() -> None:
    songs = [{"title": "昭和の男だ　ベンちゃんだ 金切みそら", "artist": "金切みそら"},
             {"title": "サイバー☆盆・盆", "artist": "花村紅"}, {"title": "盆・盆", "artist": "甲"},
             {"title": "夢", "artist": "乙"}]
    assert songs_in("昭和の男だベンちゃんだ　　キタキタ！", songs)[0][1] == ["『昭和の男だ　ベンちゃんだ』金切みそら"]
    assert songs_in("サイバー⭐︎盆•盆♪", songs) == [("サイバー盆盆", ["『サイバー☆盆・盆』花村紅"])]
    assert songs_in("いい夢を見た", songs) == []
    more = [{"title": "倉本義男のヤバ寿司", "artist": "倉本義男"}, {"title": "夢花火～サイバー演歌抄", "artist": "甲田"},
            {"title": "夢花火2026", "artist": "乙"}, {"title": "すゝめ！モダンガール", "artist": "遠野とわ"},
            {"title": "遠雷", "artist": "灯じゅん"}]
    assert [songs_in(x, more)[0][1] for x in ("ヤバ寿司！キタ！", "夢花火　甲田", "すすめ！モダンガール", "遠雷　灯じゅん👍")] == [
        ["『倉本義男のヤバ寿司』倉本義男"], ["『夢花火～サイバー演歌抄』甲田"],
        ["『すゝめ！モダンガール』遠野とわ"], ["『遠雷』灯じゅん"]]
    assert songs_in("遠雷が聞こえた", more) == []
    assert songs_in("雷音こずえ全開！", [{"title": "雷音2026", "artist": "雷音こずえ"}]) == []
    ppl = [{"name": "電音ゴリエとインカテー国"}, {"name": "NORIKO"}, {"name": "しずゑさん"}]
    assert people_in("電脳ゴリエは偽物ですか", ppl) == ppl[:1]
    assert people_in("NIRIKOさん！", ppl) == ppl[1:2]
    assert people_in("富山の春木屋さん", ppl) == []
    print("genba OK")


if __name__ == "__main__":
    _test()
