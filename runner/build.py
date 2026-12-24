# -*- coding: utf-8 -*-
"""本番の一本道（GitHub Actions版）。2026-09-05

  パスA（放送前）: 本編を作る   talk1 / traffic / sa / mail_fb / uranai / ending
  パスB（放送中）: おたよりを作る mail  ← 曲1が流れている間に、その回のチャットを見て作る

★ローカル(generate_v2.py)との違いは3つだけ。ロジックは共有する:
  1. 台本生成が `claude -p` → **Anthropic API**（ランナーにCLIが無い）
  2. 音声合成が サブプロセス+jobs.json → **runner/tts.py を直接呼ぶ**（venvが1つなので）
  3. キャラクター設定を**コードから読まず assets/character.md から読む**
     （公開リポジトリにキャラ資産を置かないため）

★台本が作れなければフォールバック台本に倒す（番組は成立する）。
★★ただし**音声のブロックが欠けたら、その回は納品しない**（2026-09-05 方針変更）。
  以前は「無音の放送より欠けた放送のほうがまし」としていたが**逆だった**。
  CEBDR24は24時間の音楽チャンネルなので、配らなければ**通常運転で曲が流れ続ける**
  ＝誰も気づかない。欠けた番組を配ると**放送に乗って気づかれる**。
"""
import argparse
import datetime
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "v2"))
sys.path.insert(0, str(ROOT / "data"))

import generate_kozue_asa as v1          # noqa: E402  天気・交通・SA・台本の分解を再利用
import generate_v2 as v2                 # noqa: E402  構成・選曲・チャット選別
import bgm                               # noqa: E402  コーナー別BGM（★本番でも敷く）
import playlist                          # noqa: E402  放送用M3U（RadioDJが読む）
import omoide                            # noqa: E402  思い出帳（過去に話したこと）
import genba                             # noqa: E402  おたよりに添える局のデータ
from runner import script_api, tts       # noqa: E402

ASSETS = ROOT / "assets"
OUT = ROOT / "out"

# ★カバーアート（2026-09-07 プロハンさん相談から）。
#   配信のオーバーレイは「いま流れているファイル」のアー写を出す仕組みで、こずえの
#   素のwavには何も入っていないため**前に流れた曲の歌手のアー写が出続けていた**。
#   → こずえの音声はmp3にして、①ID3にアー写＋アーティスト名を埋め込み、
#     ②ファイル名も「◯◯_雷音こずえ.mp3」にする（局側の名前検知にも乗せる。両対応）。
#   画像はプロハンさん支給のロゴ入りアー写（LINE 2026-09-07 08:24）。assetsはR2から来る。
COVER = ASSETS / "kozue_cover.jpg"
ALBUM = "雷音こずえのサイバー演歌モーニング"
# オーバーレイに出る想定の表示名。コーナーごとに変える
CORNER_TITLES = {
    "talk1": "オープニング", "traffic": "交通情報", "sa": "サービスエリア情報",
    "news": "ニュース", "mail": "おたより", "mail_fb": "おたより",
    "uranai": "今日の占い", "ending": "エンディング",
}


def _to_mp3(wav, mp3, corner: str, log) -> None:
    """BGM入りwavを、アー写・タグ入りのmp3にする。

    ★アー写が無い日もタグだけ埋めて続行する（番組を止めるほどの欠陥ではない。
      アーティスト名タグだけでも局側の表示が直る可能性がある）。
    """
    import subprocess
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav)]
    if COVER.exists():
        cmd += ["-i", str(COVER), "-map", "0:a", "-map", "1:0",
                "-c:v", "copy", "-disposition:v", "attached_pic",
                "-metadata:s:v", "title=Album cover",
                "-metadata:s:v", "comment=Cover (front)"]
    else:
        log.warning("★カバーアートが無い: %s（タグだけ埋めて続行）", COVER)
        cmd += ["-map", "0:a"]
    cmd += ["-c:a", "libmp3lame", "-q:a", "2", "-id3v2_version", "3",
            "-metadata", f"artist={playlist.ARTIST}",
            "-metadata", f"album={ALBUM}",
            "-metadata", f"title={CORNER_TITLES.get(corner, corner)}",
            str(mp3)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"mp3変換に失敗: {r.stderr[-400:]}")


def character() -> str:
    """★キャラクター設定は assets（R2から取得）から読む。コードには置かない。"""
    p = ASSETS / "character.md"
    if not p.exists():
        raise SystemExit(f"キャラクター設定が無い: {p}（R2からassetsを取得したか確認）")
    return p.read_text(encoding="utf-8").rstrip()


def _synth_checked(body: str, wav: Path, name: str, takes: int, log) -> None:
    """合成して、声が伸びっぱなしなら乱数の種を変えて作り直す（2026-12-25）。

    ★12/25 のエンディングが「言葉ああああ」と2秒伸びて放送に乗った。種を固定しているので、
      同じ台本を同じ種で作り直しても必ず同じ失敗になる。だから種を1つずらす。
    ★全部だめなら、いちばん伸びの短い回を使う（番組は止めない。警告は出す）。
    """
    import shutil
    import soundfile as sf
    from runner import nobi
    best, keep = None, wav.with_suffix(".best.wav")
    for i in range(takes):
        tts.synth(body, str(wav), corner=name, seed=tts.SEED + i)
        data, sr = sf.read(str(wav))
        sec, at = nobi.longest(data, sr)
        log.info("  %s 伸びの検査: いちばん長い所 %.2f秒（%.1f秒目）", name, sec, at)
        if sec < nobi.LIMIT:
            keep.unlink(missing_ok=True)      # out/ に残すと放送機まで運ばれる
            return
        log.warning("★%s 声が %.1f秒伸びている（%.1f秒目）→ 種を変えて作り直す", name, sec, at)
        if best is None or sec < best[0]:
            best = (sec, i)
            shutil.copy2(wav, keep)
    shutil.move(str(keep), str(wav))
    print(f"::warning title=★声の伸びが直らなかった（{name}）::{best[0]:.1f}秒。放送を耳で確かめること")


def synth_segments(segs, outdir: Path, log, only: str = "",
                   takes: int = 4) -> tuple[list[Path], list[str]]:
    """ブロックごとに合成。1つ落ちても他を巻き込まないが、**落ちたことは必ず返す**。

    ★2026-09-05 方針変更: 以前は「無音の放送より欠けた放送のほうがまし」としていたが、
      **逆だった**（nordw）。CEBDR24は24時間の音楽チャンネルなので、番組を配らなければ
      **通常運転で曲が流れ続けるだけ＝誰も気づかない**。
      欠けた番組を配ると**放送に乗って気づかれる**。
      → **不完全な番組は配らない。**
    """
    made: list[Path] = []
    # ★欠けたブロックを覚えておく。呼び元が「配るかどうか」を決める
    failed: list[str] = []
    for idx, (name, body) in enumerate(segs, 1):
        if only and name != only:
            continue
        wav = outdir / f"seg_{idx:02d}_{name}.wav"
        t0 = time.time()
        # ★1回だけ作り直す（2026-09-05）。実際に news が1回で落ちて欠けた。
        #   合成は外部プロセス＋モデル読み込みを伴うので、一過性の失敗がありうる。
        err = None
        for attempt in (1, 2):
            try:
                _synth_checked(body, wav, name, takes, log)
                err = None
                break
            except Exception as e:
                # ★★例外の中身を必ず出す（2026-09-05）。
                #   以前は `%s` で例外を出していたが**メッセージが空の例外**だったため、
                #   ログに「合成に失敗（このブロックは飛ばす） news: 」とだけ残り、
                #   **原因がまったく分からなかった**。型とトレースバックを出す。
                import traceback
                err = e
                log.error("合成に失敗 %s (%d回目) %s: %s\n%s",
                          name, attempt, type(e).__name__, e, traceback.format_exc())
        if err is not None:
            failed.append(name)
            continue
        import soundfile as sf
        d = sf.info(str(wav)).duration
        cps = len(body) / d if d else 0
        log.info("%s %.1f秒 %.1f字/秒", name, d, cps)
        # ★字/秒の番人。8を超えたら台本の一部が音から落ちている疑い
        #   （2026-09-04 実測: 参照音声の書き起こし不足で塊の頭が消え7.9字/秒になった）
        # ⚠ 必ず**BGMを敷く前**に測る。BGMは前後に無音(lead/tail)を足すので、
        #   混ぜたあとの長さで割ると字/秒が薄まって番人が効かなくなる。
        if cps > 8.0:
            log.warning("★%s は速すぎる（%.1f字/秒）。台本の脱落を疑う", name, cps)

        # ★★BGMを敷く（2026-09-05 修正）。
        #   これが**本番に無かった**。BGMを敷くのは make_through.py だけで、
        #   それはローカル専用（通しmp3を作るためのもの）。本番ワークフローは
        #   一度も呼んでいなかった＝**納品されていたのは裸の声**。
        #   nordwが耳で決めた OP5秒待ち・イントロ明け-2dB・ニュース専用BGM は
        #   全部ローカルにしか効いていなかった。
        #   ⚠ 失敗したらブロックを欠けたものとして扱う（＝この回は配らない）。
        #     BGM無しの回を黙って配ると、**放送に乗るまで誰も気づけない**。
        try:
            mixed = bgm.mix(wav, name, outdir / f"seg_{idx:02d}_{name}_bgm.wav")
            wav.unlink(missing_ok=True)
            (outdir / f"seg_{idx:02d}_{name}_bgm.wav").rename(wav)
            log.info("  BGM %s → %.1f秒", bgm.BGM_MAP.get(name, "（無し）"), mixed)
        except Exception as e:
            import traceback
            log.error("BGMに失敗 %s %s: %s\n%s", name, type(e).__name__, e,
                      traceback.format_exc())
            failed.append(name)
            continue

        # ★★mp3化＋アー写埋め込み（2026-09-07）。ファイル名は playlist._seg_path と
        #   対になっている（`_雷音こずえ.mp3`）。**片方だけ変えると納品が全滅する。**
        #   ⚠ 失敗したら欠けたブロック扱い（wavのまま黙って配ると、局のオーバーレイに
        #     前の曲の歌手のアー写が出る＝気づかれるまで直せない）。
        mp3 = outdir / f"seg_{idx:02d}_{name}_{playlist.ARTIST}.mp3"
        try:
            _to_mp3(wav, mp3, name, log)
            wav.unlink()
        except Exception as e:
            log.error("mp3化に失敗 %s: %s", name, e)
            failed.append(name)
            continue
        made.append(mp3)
    return made, failed


def run(pass_name: str, day: datetime.date, no_audio: bool, traffic_live: bool,
        hour: int = 6, only: str = "") -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("build")
    t0 = time.time()
    outdir = OUT / day.isoformat()
    outdir.mkdir(parents=True, exist_ok=True)

    if pass_name == "redo":
        # ★できあがった番組の1ブロックだけ、同じ台本で声を作り直す（2026-12-25）。
        #   out/ には触らず redo/ に1本だけ置く。おたよりの回と時間が重なっても、ほかのファイルを巻き戻さない。
        segs = v1.parse_segments((outdir / "script_a.md").read_text(encoding="utf-8"))
        dst = ROOT / "redo" / day.isoformat()
        dst.mkdir(parents=True, exist_ok=True)
        made, failed = synth_segments(segs, dst, log, only=only)
        log.info("作り直し: %s 失敗: %s", [p.name for p in made], failed)
        return 0 if len(made) == 1 and not failed else 1

    if pass_name == "a":
        pack = v2.build_pack(day, log, traffic_live)
        (outdir / "datapack.json").write_text(
            json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("テーマ: %s", pack["theme_of_today"])
        log.info("曲1: %s / %s (%d秒)", pack["song1"]["title"],
                 pack["song1"]["artist"], pack["song1"]["sec"])
        # ★思い出帳（2026-11-22）。同じテーマ・同じ種の過去回で話したことを渡す。
        #   ⚠ 空でも番組は作る。ただし件数は必ずログに出す（静かに効いていない状態を見えるように）
        led = omoide.load()
        past = omoide.past_for(day, pack, led)
        log.info("思い出帳: 台帳 %d日分から %d件を渡す %s", len(led), len(past),
                 [(p["date"], p["corner"]) for p in past])
        prompt = v2.PROMPT_A.format(
            character=character(), rules=v2.COMMON_RULES,
            datapack=json.dumps(pack, ensure_ascii=False, indent=2),
            past=omoide.render(past))
    else:
        pack = json.loads((outdir / "datapack.json").read_text(encoding="utf-8"))
        chat = v2.load_chat(outdir, log)
        kept, dropped = v2.filter_chat(chat["messages"])
        for d in dropped:
            log.warning("チャット除外[%s]: %s", d["_why"], d["text"][:40])
        log.info("チャット %d件中 %d件を採用", len(chat["messages"]), len(kept))
        # ★★★おたよりが0通なら**台本を作らない**（2026-09-10 実際に事故った）。
        #   空のまま PROMPT_B に渡すと、モデルは「2〜3通を紹介する」という指示に従って
        #   **架空のリスナーを創作する**。実際に 2026-09-10 の6/7/8時、誰も書いていない回で
        #   「みかんさん・てっちゃんさん・くろねこさん」が捏造され、**放送に乗った**
        #   （亡くなった母の話まで作られた）。fake_chat に倒れたのではなく、**純粋な創作**。
        #   ⚠ プロンプトで「無ければ書くな」と頼む形にしない。**コードで止める。**
        #     生成させなければ、パスAが作ったフォールバック版（こずえが自分で答える回）が
        #     そのまま流れる＝番組は成立し、嘘は乗らない。
        import listeners
        real_chat = (outdir / "chat_live.json").exists()   # 無い時は試作用の作り物
        # ★★遅れて届いたおたより（2026-12-02 nordw「締め切りに間に合わなかったお便り、次の時間帯でふれる」）。
        #   chat_collect.py が「前の時間の締め切り後〜今回の受付前」の書き込みを late に入れてくる。
        #   6時の回の late は前の日の8時の回の分＝**きのうのテーマ**。
        late_raw = []
        if real_chat:
            try:
                late_raw = json.loads((outdir / "chat_live.json").read_text(
                    encoding="utf-8")).get("late") or []
            except Exception as e:
                log.warning("遅れて届いた分が読めない（無視して続行）: %s", e)
        # ★★6時の回は、前の日の 9:05 の回（morning.yml の late8 ジョブ）が保存した
        #   8:04〜9:00 の書き込みを足す（2026-12-09）。翌朝6時に API から拾う作りは働かなかった:
        #   12/02〜12/09 の7回とも0件。12/09 6:01 の実測で、同じ配信なのに API が返したのは
        #   前夜 23:57 以降の3件だけ＝前の日の朝までは遡らない。だから当日の 9:05 に取っておく。
        if hour == 6:
            p8 = ROOT / "state" / "late8" / "late8.json"
            try:
                j8 = json.loads(p8.read_text(encoding="utf-8"))
                want = (day - datetime.timedelta(days=1)).isoformat()
                if (j8.get("late_window") or [""])[0].startswith(want):
                    seen8 = {(m.get("author"), m.get("text")) for m in late_raw}
                    add8 = [m for m in j8.get("late") or [] if (m.get("author"), m.get("text")) not in seen8]
                    late_raw = late_raw + add8
                    log.info("きのう9時に取っておいた8時の回の遅れた分: %d件", len(add8))
                else:
                    log.warning("★8時の回の遅れた分の保存が %s のものではない（%s）→ 持ち越しなし",
                                want, (j8.get("late_window") or ["?"])[0])
            except FileNotFoundError:
                log.warning("★8時の回の遅れた分の保存が無い（9:05の回が走らなかった？）→ 持ち越しなし")
            except Exception as e:
                log.warning("8時の回の遅れた分が読めない（無視して続行）: %s", e)
        late, late_drop = v2.filter_chat(late_raw)
        for d in late_drop:
            log.warning("遅れて届いた分の除外[%s]: %s", d["_why"], d["text"][:40])
        yesterday = hour == 6
        late_theme = (v2.pick_theme(day - datetime.timedelta(days=1)) if yesterday
                      else pack["theme_of_today"])
        late = [{**m, "theme": late_theme} for m in late]
        log.info("遅れて届いたおたより: %d件中 %d件を採用（%s）", len(late_raw), len(late),
                 "きのうの8時の回の分" if yesterday else "前の時間の分")
        if not kept and not late:
            log.warning("★おたよりが0通 → **パスBは何も作らない**"
                        "（フォールバック版おたよりがそのまま流れる）")
            return 0
        # ★おたより帳（2026-12-02）。前にも書いてくれた人には、前回分を添える
        prev = listeners.past_for(kept + late, day) if real_chat else {}
        log.info("おたより帳: %d人中 %d人が前にも書いてくれた人", len(kept) + len(late), len(prev))
        mails = "\n".join(listeners.render(m, prev) for m in kept) or "（今回の受付には、まだ届いていない。曲の間に届いた体で話さない）"
        # ★song2は渡さない（2026-09-09）。曲2はおたよりより前に流れるので紹介しない。
        prompt = v2.PROMPT_B.format(
            character=character(), rules=v2.COMMON_RULES,
            theme=pack["theme_of_today"], mails=mails,
            late=v2.render_late([listeners.render(m, prev) for m in late], late_theme, yesterday),
            next_note=v2.next_note(hour),
            station=genba.render(kept + late, pack, log))
        kept = kept + late      # おたより帳には両方書く

    (outdir / f"prompt_{pass_name}.txt").write_text(prompt, encoding="utf-8")
    fell_back = False
    try:
        script = script_api.generate(prompt, log)
    except Exception as e:
        # ★v1の fallback_script は使わない。v1は曲1曲の構成で、v2のpackには
        #   `song_of_today` が無く KeyError で落ちる（2026-09-05 実測）。
        #   最後の砦が落ちたら意味がないので、v2構成の専用フォールバックを持つ。
        log.error("台本生成に失敗: %s", e)
        if pass_name == "b":
            # ★パスBは落ちてよい。パスAで作ったフォールバック版おたよりが既にあるので、
            #   下手なものを上書きせず、何も作らずに正常終了する。
            log.warning("おたよりは作らない。パスAのフォールバック版が流れる")
            return 0
        # ★★★フォールバックに倒れたことを**目立たせる**（2026-09-18 追加）。
        #   9/16・9/17、台本が max_tokens で打ち切られてフォールバック番組が
        #   2日続けて放送されたのに、**3日間気づけなかった**。
        #   ジョブは緑（フォールバックは成功扱い）、納品も正常、ログのERRORは
        #   誰も見ない——**静かに劣化する形**だった。
        #   ⚠ 番組は止めない（フォールバックは番組を守る仕組みなので正しく働いている）。
        #     ただし「今日はフォールバックだった」は**必ず人に届く形**にする。
        print("::warning title=★台本生成に失敗・フォールバック番組が放送されます::"
              f"{e}")
        from runner import fallback
        script = fallback.build(pack)
        fell_back = True
    (outdir / f"script_{pass_name}.md").write_text(script, encoding="utf-8")

    segs = v1.parse_segments(script)
    log.info("台本OK: %s", [s[0] for s in segs])

    # ★★読み検査（英字の検出＋カタカナの書き出し）。**本番でも必ず通す**。
    #   ⚠ これを入れるまで **ローカル(generate_v2.py)からしか呼ばれていなかった**
    #     ＝英字の検出も、毎朝の読みの記録も、本番では走っていなかった。
    #   ★2026-09-05 だけで同じ形の事故が3回:
    #     参照音声(ニュースのテンション) / BGM / この読み検査。
    #     **「ローカルで直した」と「本番で直った」は別。**
    #   ★落ちても番組は止めない（気づくための仕組みであって、直す仕組みではない）。
    from v2 import yomi_check
    yomi_check.write(segs, outdir.resolve(), log)

    # ★「次の回でも読む」等、守れない約束を言っていないか（2026-10-05）。
    #   受付後の書き込みを持ち越す仕組みは無い（nordw判断で約束のほうを消した）。自動では直さず警告だけ出す。
    #   ★2026-12-02: 持ち越す仕組みができた（遅れて届いた分は次の時間に読む）。ただしパスAの台本は
    #     6・7・8時で同じものが流れるので、時間に依る約束は言えない。約束はパスB（その回だけの台本）に任せ、
    #     ここではパスAだけを見張る。
    import re as _re
    for _name, _body in (segs if pass_name == "a" else []):
        _m = _re.search(r"(次の回|次回)[^。！？\n]{0,8}読む|(?<!曲目の)(あとで|後で)読む|また[^。！？\n]{0,4}読む", _body)
        if _m:
            print(f"::warning title=★守れない約束を言っている（{_name}）::「{_m.group(0)}」"
                  "受付後の書き込みを次の回で読む仕組みは無い")
            log.warning("★守れない約束: %s 「%s」", _name, _m.group(0))

    # ★台本を作る側の言葉が台詞に漏れていないか（2026-12-25）。12月に「もう四段目に入ったところ」
    #   「続きものの話もするわ」「もう十七回目」が放送に乗った。直さず警告だけ出す。
    for _name, _body in segs:
        _m = _re.search(r"[一二三四1-4]段目|続きもの|登場回数|(十[一二三四五六七八九]?|[1-9][0-9])回目", _body)
        if _m:
            print(f"::warning title=★裏の言葉が台詞に出ている（{_name}）::「{_m.group(0)}」")
            log.warning("★裏の言葉: %s 「%s」", _name, _m.group(0))

    # ★★読みの二重チェック（2026-09-10）。pyopenjtalk と UniDic で読ませて、
    #   **食い違ったところだけ**知らせる。きっかけは「急がば回れ」が
    #   **キューガバマワレ**と読まれて 9/7 の放送に乗っていたこと。
    #   固有名詞なら置換表・辞書に載せる話だが、これは**一般語の読み間違い**で、
    #   事前に気づく手立てが無かった。
    #   ⚠ **自動で直さない**（yomi_check と同じ規律）。カタカナで上書きすると
    #     アクセント句が壊れる（歌手名の句割れの主犯がこれだった）。
    #     直すときは voice/userdict_entries.csv に**アクセント付きで**入れる。
    #   ★実測: 素朴に比べると台本2本で113語も出たが（長音の表記違い等）、
    #     同じ範囲どうしで比べて表記の流儀を正規化したら **0語** になった。
    #     ＝出たら本物、として扱える。
    try:
        from v2 import yomi_diff
        rows = yomi_diff.diffs("\n".join(b for _, b in segs))
        for s, o, u in rows:
            log.warning("★読みが怪しい: %s → pyopenjtalk=%s / UniDic=%s", s, o, u)
        if rows:
            print(f"::warning title=読みが怪しい語::{len(rows)}語 "
                  f"({', '.join(s for s, _, _ in rows[:5])})")
    except Exception as e:
        log.warning("読みの二重チェックは動かなかった（番組は続行）: %s", e)

    # ★★語尾の偏りを見る（2026-09-12）。nordw「〜ね。〜ね。としつこさを感じる」。
    #   9/8 に「一文は15字前後」に変えたら、文数が増えたぶん語尾の数も増えて
    #   既定の「〜ね。」が連発した（9/5 31%・最長2 → 9/12 **41%・最長5**）。
    #   ⚠ **長さの規律を足すと、語尾の単調さが副作用で出る**。長さだけ見ていると
    #     気づけず、耳で指摘されるまで4日かかった。だから機械に見張らせる。
    #   ★直さない。語尾はキャラの声そのものなので、直すのはプロンプト側。
    try:
        from v2 import gobi
        st, gw = gobi.check("\n".join(b for _, b in segs))
        log.info("語尾: 文%d本 平均%.1f字 「〜ね」%d本(%.0f%%) 最長連続%d",
                 st["n"], st["avg_len"], st["ne"], st["ne_ratio"] * 100, st["ne_run"])
        for w in gw:
            log.warning("★語尾が偏っている: %s", w)
        if gw:
            print(f"::warning title=語尾が偏っている::{' / '.join(gw)}")
    except Exception as e:
        log.warning("語尾チェックは動かなかった（番組は続行）: %s", e)

    if not no_audio:
        # ★おたよりは締切があるので、作り直しは1回まで（1回で約70秒のびる）
        made, failed = synth_segments(segs, outdir, log, takes=4 if pass_name == "a" else 2)
        log.info("音声 %d本", len(made))
        if not made:
            log.error("音声が1本も作れなかった")
            return 1
        # ★★ブロックが1つでも欠けたら**配らない**（2026-09-05 方針変更）。
        #   実際に news が合成に失敗し、**6/7ブロックの番組が正常扱いで納品された**。
        #   CEBDR24は24時間の音楽チャンネル。配らなければ曲が流れ続けるだけで、
        #   誰も気づかない。欠けた番組を配ると放送に乗って気づかれる。
        #   ⚠ ここで失敗させると、後続の「R2へ納品」ステップに進まない＝配られない。
        # ★★2026-09-06: M3Uを前半・後半に割ったので、**諦める範囲も半分で済む**。
        #   前半が欠けた → 番組ごと配らない（従来どおり）
        #   後半だけ欠けた → **前半は配る**。後半のM3Uが書かれないので、
        #                    曲2のあとはそのまま通常の曲へ落ちる＝方針は同じ
        #   ⚠ どちらの半分かは playlist.half_of() に聞く。ここに写経すると、
        #     並びを変えたとき片方だけ直る。
        if failed:
            fatal = [n for n in failed if playlist.half_of(n) != "b"]
            if fatal:
                log.error("★前半のブロックが欠けたので**この回は納品しない**: %s", failed)
                log.error("  → 番組は流れず、通常の曲が流れ続ける（意図した挙動）")
                return 1
            log.error("★後半のブロックが欠けた: %s → **前半だけ配る**", failed)
            log.error("  → 曲2のあとは通常の曲へ落ちる（番組の前半は放送される）")

        # ★★放送用のM3Uを書く（2026-09-05）。RadioDJの
        #   「Load M3U Playlist by Date Mask」がこれを読む。
        #   曲もブロックも**並び順ごとこちらが決める**ので、こずえが読み上げた曲と
        #   流れる曲が必ず一致する（`infra/RADIODJ_SIYOU.md` に調査の全文）。
        #   ⚠ M3Uが無ければRadioDJは何も差し込まず、Auto DJの曲が流れ続ける
        #     ＝事故の時に無音にならない（イベントの Open Positions を `Top` にすること）。
        # ★★ジングルは複数ありうる（2026-09-06 nordw指摘）。assets/bgm/jingle*.wav を全部配る。
        #   どれを使うかは playlist.py が**日付から**決める（ランダムにしない＝再現できる）。
        jins = sorted((ASSETS / "bgm").glob("jingle*.wav"))
        if not jins:
            # ★ここは警告で済ませない。M3Uに書いた行のファイルが無い状態を作ると、
            #   放送中にRadioDJがそこで詰まる。**欠けた番組は配らない**の方針どおり止める。
            log.error("★ジングルが1本も無い: %s → この回は納品しない", ASSETS / "bgm")
            return 1
        import shutil
        for j in jins:
            shutil.copy2(j, outdir / j.name)
        log.info("ジングル %d本: %s", len(jins), [j.name for j in jins])
        # ★★パスBは**後半だけ**書き直す（2026-09-06）。
        #   前半は放送開始時にRadioDJが既に読み込んでいるので、書き換えても読み直されない。
        #   触ると「直したつもりで直っていない」を作るだけなので、halves で明示的に外す。
        made_m3u = playlist.build(
            day, outdir, pack, log,
            hours=playlist.BROADCAST_HOURS if pass_name == "a" else [hour],
            halves=("a", "b") if pass_name == "a" else ("b",))
        if not made_m3u:
            log.error("★M3Uが1本も書けなかった → この回は納品しない")
            return 1

        # ★思い出帳に書く（2026-11-22）。**納品が決まったパスAの本物の台本だけ**。
        #   フォールバック台本・台本の下見(no_audio)・納品しなかった回は書かない
        #   （放送されていない話を「もう話した」にしない）。
        #   ★落ちても番組は止めない。書き戻しは後続の「ニュース台帳を書き戻す」が state/ ごと運ぶ。
        if pass_name == "a" and not fell_back:
            omoide.save(day, pack, segs, omoide.summarize(segs, log), log=log)
        # ★おたより帳に書く（2026-12-02）。本物のチャットの回だけ（作り物の人を常連にしない）
        if pass_name == "b" and real_chat:
            listeners.save(kept, day, pack["theme_of_today"], log=log)

        # ★★アーカイブ（2026-09-09 nordw依頼）。トーク通しを1本のmp3にまとめる。
        #   ⚠ **回ごとに作る**のが肝。おたよりは回ごとに違うのに、パスBは
        #     `seg_01_mail_*.mp3` を同じ名前で上書きするので、あとから作ると
        #     **最後の回（8時）のおたよりしか残らない**。だからパスBの直後に作る。
        #   ★曲とジングルは入らない（この機械に無い＝VPS上にしかある）。
        #     曲込みの完全版は infra/vps/kozue_archive.ps1 がVPS側で作る。
        #   ★落ちても番組は止めない。アーカイブは放送の後工程。
        # ⚠ 置き場所は **out/ の外**（ROOT/archive）。out/ はVPSが丸ごと降ろすので、
        #   中に置くと放送機に毎日20MB積もり、しかも prune --days 7 で消える。
        from v2 import archive
        try:
            archive.from_segments(
                day, outdir, ROOT / "archive", log.info,
                hour=hour if pass_name == "b" else None, cover=COVER)
        except Exception as e:
            log.error("★アーカイブに失敗（番組は続行）: %s", e)

    log.info("=== パス%s 完了 %.1f秒 ===", pass_name.upper(), time.time() - t0)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pass", dest="pass_name", choices=["a", "b", "redo"], required=True)
    ap.add_argument("--only", default="", help="redo専用。作り直すブロック名（ending など）")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD（既定は今日）")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--traffic-live", action="store_true")
    # ★パスBは「何時の回か」を知る必要がある。おたよりは回ごとに作り直すので、
    #   その回のM3Uだけを書き直す。パスAは6/7/8の3本まとめて書くので使わない。
    ap.add_argument("--hour", type=int, default=6, help="パスB専用。何時の回か（6/7/8）")
    a = ap.parse_args()
    day = (datetime.date.fromisoformat(a.date) if a.date
           else datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date())
    if a.pass_name == "redo" and not a.only:
        ap.error("--pass redo には --only が要る")
    return run(a.pass_name, day, a.no_audio, a.traffic_live, a.hour, a.only)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
