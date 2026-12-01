# -*- coding: utf-8 -*-
"""思い出帳：過去の放送で話した中身を、次の台本に「もう話した話」として渡す（2026-11-22）。

★なぜ要るか（2026-11-22 検証・放送台本アーカイブ/ネタ分析_2026-11-22/REPORT.md）
  テーマ・交通の種・占いの切り口は、日付×素数で表から引いている。どれも表の件数ぶんの
  日数で一周するのに、**台本を書く Claude には過去の台本を渡していなかった**。
  同じテーマ・同じ種を渡されるたびに、いちばん出やすい話を引き直す。
  実測では、テーマが20日後に戻った回の思い出話の24%が同じ出来事の言い回し違いだった。
  交通の思い出は21日周期で60%が話し直しだった。
  nordw（毎朝リスナーとして聴いていた）「代わり映えしない感は否めなかった」。

★★渡すのは**1行の要約**。台詞の全文は渡さない（2026-11-22 実験、3日×3通り）。
  全文を渡すと話の中身は変わったが、渡した台詞の言い回しを写す文が 3〜4倍 に増えた
  （3→12, 1→11, 7→11 文。エンディングの締めまで写した）。
  要約で渡した版は、写しが渡さない版と同じ程度（3, 2, 3 文）に戻り、話の中身は変わった。
  要約は放送が納品できたあとに、同じAPIで1回だけ作る（summarize）。

★しくみはニュースの台帳（v2/news.py）と同じ。state/ に置き、R2 で日をまたいで引き継ぐ。
  引くキーはコーナーごとに変える:
    talk1・mail_fb・ending … 同じテーマの回
    traffic                … 同じ思い出の種の回
    uranai                 … 同じ切り口の回
    sa                     … 同じ思い出の種の回
★ここで落ちたら放送が飛ぶ。読み書きはすべて空に倒す（例外を外へ出さない）。
"""
import datetime
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
LEDGER = BASE / "state" / "omoide.json"
# ★台帳が始まる前（〜11/17）の放送の要約。state 側に同じ日があれば state が勝つ
SEED = BASE / "v2" / "omoide_seed.json"
KEEP_DAYS = 120      # テーマ20日周期で約6回ぶん。台帳が永久に伸びないように
SHOW_N = 2           # 同じキーの過去回を何回ぶん渡すか（新しい順）

# どのコーナーを、datapack のどのキーで引くか
_BY = {
    "theme_of_today": ("talk1", "mail_fb", "ending"),
    "traffic_episode": ("traffic",),
    "uranai_angle": ("uranai",),
    "sa_episode": ("sa",),
}
_CORNERS = [c for cs in _BY.values() for c in cs]
_NAMES = {"talk1": "オープニングの思い出話", "mail_fb": "予備のおたより",
          "ending": "エンディング", "traffic": "交通情報の思い出",
          "uranai": "占い", "sa": "SAの思い出"}


def _read(p: Path) -> dict:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return {}


def load(path: Path = LEDGER, seed: Path = SEED) -> dict:
    return {**_read(seed), **_read(path)}


def save(day: datetime.date, pack: dict, segs, sums: dict,
         path: Path = LEDGER, log=None) -> bool:
    """その日の分を書き足す。同じ日は上書き（再実行・前夜の先行生成で二重に積まない）。
    ★全文(segs)も残す。要約に失敗した日を、あとから作り直せるように。"""
    try:
        led = _read(path)
        led[day.isoformat()] = {
            **{k: pack.get(k) for k in _BY},
            "sum": sums,
            "segs": {n: b for n, b in segs if n in _CORNERS},
        }
        cut = (day - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        led = {d: v for d, v in sorted(led.items()) if d >= cut}
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
        return True
    except Exception as e:
        if log:
            log.warning("思い出帳に書けなかった（放送は続ける）: %s", e)
        return False


SUM_PROMPT = """ラジオ台本のコーナーを、それぞれ1行（60字以内）に要約する。
要約に入れるのは「話した出来事（だれと・どこで・何が起きたか）と、使った小道具・オチ」だけ。
占いのコーナーは「1位・2位・3位・最下位の中身と、ラッキーアイテム」を並べる。
エンディングは「締めで言った励ましの中身」。
台詞の言い回しは写さない（要約の言葉で書く）。挨拶・募集の案内・名乗りは書かない。
★曲名・曲紹介・歌手名・天気は書かない（曲名は表記がずれると読み間違いの元になる）。
出力は1コーナー1行、「コーナー名<TAB>要約」の形だけ。ほかに何も書かない。

"""


def summarize(segs, log=None) -> dict:
    """コーナーごとの1行要約。失敗したら空（＝その日は渡さないだけ。放送には関係しない）。"""
    body = {n: b for n, b in segs if n in _CORNERS}
    if not body:
        return {}
    try:
        import anthropic
        from runner.script_api import MODEL
        req = SUM_PROMPT + "".join(f"=== {n} ===\n{b.strip()}\n\n" for n, b in body.items())
        # ★納品の前に走るので、詰まらせない。既定は10分待ち・2回再試行（＝最悪30分）
        client = anthropic.Anthropic(timeout=60, max_retries=1)
        # ★max_tokens は考える分も食う（台本で16000が足りなくなった実績あり）。要約でも余裕を持たせる
        msg = client.messages.create(
            model=MODEL, max_tokens=8000, messages=[{"role": "user", "content": req}])
        text = "".join(b.text for b in msg.content if b.type == "text")
        out = _parse(text, body)
        if log:
            log.info("思い出帳: 要約 %d/%d コーナー", len(out), len(body))
        if not out:
            # ★0件のまま黙って溜まると、思い出帳が効いていないことに気づけない
            print("::warning title=思い出帳の要約が0件::"
                  f"返答の先頭: {text[:120]!r}", flush=True)
        return out
    except Exception as e:
        if log:
            log.warning("思い出帳: 要約に失敗（放送は続ける）: %s", e)
        return {}


def _parse(text: str, body) -> dict:
    """「コーナー名<TAB>要約」。TABの代わりにコロンや空白で返ってきても読む。"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*[-*・]?\s*(?:===\s*)?(\w+?)(?:\s*===)?\s*(?:\t|[:：]|\s{2,}|\s)\s*(.+)", line)
        if m and m.group(1) in body and m.group(1) not in out:
            out[m.group(1)] = m.group(2).strip()
    return out


def past_for(day: datetime.date, pack: dict, led: dict, n: int = SHOW_N) -> list[dict]:
    """今日より前で、キーが一致する回の該当コーナーの要約を返す。要約が無い回は飛ばす。"""
    out = []
    today = day.isoformat()
    for key, corners in _BY.items():
        val = pack.get(key)
        if not val:
            continue
        hits = [d for d, v in sorted(led.items()) if d < today and v.get(key) == val]
        for d in hits[-n:]:
            for c in corners:
                s = (led[d].get("sum") or {}).get(c)
                if s:
                    out.append({"date": d, "corner": c, "text": s})
    return out


def render(past: list[dict]) -> str:
    """プロンプトに入れる節。無ければ空文字（＝従来どおりのプロンプト）。"""
    if not past:
        return ""
    head = (
        "# これまでの放送で、もう話したこと（2026-11-22 追加）\n"
        "下は、今日と同じテーマ・同じ思い出の種・同じ占いの切り口だった過去の回で、"
        "話した中身の要約。聞き手は毎朝聴いている。\n"
        "★★**同じ出来事・同じ小道具・同じオチを、もう一度話さない。**"
        "言い回しを変えただけの同じ話は、聞き手にはすぐ分かる"
        "（nordw「代わり映えしない感は否めなかった」）。"
        "そのコーナーでは、**下に無い別の出来事**を選ぶ。\n"
        "★占いは、同じ切り口でも**順位の中身とラッキーアイテムを下と変える**。\n"
        "★エンディングの励ましも、下と違う角度から言う。\n")
    rows = [f"- {p['date']}・{_NAMES[p['corner']]}: {p['text']}" for p in past]
    return head + "\n".join(rows) + "\n\n"


def _test() -> None:
    """壊れたら落ちる最小の確認。"""
    import tempfile
    d = datetime.date(2026, 12, 1)
    pack = {"theme_of_today": "T", "traffic_episode": "E", "uranai_angle": "U", "sa_episode": None}
    segs = [("talk1", "あ"), ("news", "読まない"), ("traffic", "い")]
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "o.json"
        assert save(d, pack, segs, {"talk1": "要約あ"}, path=p)
        led = load(p, seed=Path(t) / "none.json")
        assert "news" not in led[d.isoformat()]["segs"]
        nxt = d + datetime.timedelta(days=20)
        past = past_for(nxt, pack, led)
        assert past == [{"date": "2026-12-01", "corner": "talk1", "text": "要約あ"}], past
        assert past_for(d, pack, led) == []          # 当日は自分を引かない
        assert "要約あ" in render(past) and render([]) == ""
    b = {"talk1": 1, "uranai": 1, "ending": 1, "sa": 1}
    got = _parse("talk1\tA\nuranai: B\n- ending：C\nsa  D\nnews\tX", b)
    assert got == {"talk1": "A", "uranai": "B", "ending": "C", "sa": "D"}, got
    print("omoide OK")


if __name__ == "__main__":
    _test()
