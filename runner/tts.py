# -*- coding: utf-8 -*-
"""こずえ固有声の合成（GitHub Actions版）。2026-09-05

★ローカルの C:\\tts\\kozue_tts.py の移植。**設定値は必ず一致させる**。
  ここがズレると、聴き比べて決めた音（速度・間・参照音声）が本番で再現されない。

  ★値は v2/voice_config.py にある（ここには写さない）。
    ★cut5（読点ごとに切って貼る）には戻さないこと。読点のたびに間が空き、
      断片ごとに抑揚がリセットされて「流暢でない」音になる（2026-09-04 nordw耳判定）。

★参照音声はコーナーごとに変える。GPT-SoVITSでは**喋り方は参照音声が決める**
  （音色は重みに焼いてある）。OPだけ元気にするための仕組み。

⚠⚠ 参照音声とその書き起こしは**必ず対で、全文**であること。
   書き起こしが足りないと、モデルが辻褄合わせに**合成文の冒頭を食う**。
   実測: 「私の親友なの。」を書き落としていたせいで
   「おはようございます！」が5回中5回消えた（2026-09-04）。
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GSV = ROOT / "gsv"
ASSETS = ROOT / "assets"

# ★★設定は v2/voice_config.py が正本（2026-09-05）。ここに数値を書かない。
#   以前はここに独立した写しがあり、**実際に食い違った**:
#   ニュース用の参照音声をローカルにだけ足していて、本番は既定の朗読のままだった。
#   ＝nordwの「ニュースのテンションを1段階上げよう」が本番で効いていなかった。
sys.path.insert(0, str(ROOT))
from v2 import voice_config as VC          # noqa: E402

SPEED = VC.SPEED
FRAGMENT_INTERVAL = VC.FRAGMENT_INTERVAL
SPLIT_METHOD = VC.SPLIT_METHOD
SEED = VC.SEED
PARALLEL_INFER = VC.PARALLEL_INFER
# コーナー別の参照音声（＝喋り方）。ファイル名だけ正本から取り、置き場所はこちらで結合する
_REFS = VC.resolve(ASSETS / "ref")
REF_DEFAULT = _REFS[""]
REF_BY_CORNER = {k: v for k, v in _REFS.items() if k}

_tts = None
_warmed = False   # ★最初の1本を捨てたか
_iro_ng = False   # 新しい声が転んだか。転んだら、この回の残りはいままでの声で通す


def get_tts():
    global _tts
    if _tts is None:
        os.chdir(GSV)
        sys.path.insert(0, str(GSV))
        sys.path.insert(0, str(GSV / "GPT_SoVITS"))
        from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config
        cfg = TTS_Config({"custom": {
            "device": "cpu", "is_half": False, "version": "v2Pro",
            "t2s_weights_path": str(ASSETS / "models" / "kozue-e15.ckpt"),
            "vits_weights_path": str(ASSETS / "models" / "kozue_e10_s480.pth"),
            "bert_base_path": "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
            "cnhuhbert_base_path": "GPT_SoVITS/pretrained_models/chinese-hubert-base",
        }})
        _tts = TTS(cfg)
    return _tts


def _fix_yomi(text: str, kakko: bool = False) -> str:
    """読み替え層。無くても合成は止めない（番組を落とさない）。"""
    try:
        sys.path.insert(0, str(ROOT / "v2"))
        import yomi
        return yomi.fix(text, kakko)
    except Exception:
        return text


def synth(text: str, out_path: str, corner: str | None = None,
          speed: float = SPEED, seed: int = SEED) -> str:
    import soundfile as sf
    # ★★出力先は get_tts() の**前に**絶対パスへ直すこと（2026-09-05 実測でバグ）。
    #   get_tts() は GPT-SoVITS のフォルダへ chdir する。その後に相対パスを解決すると
    #   gsv/out/ に書かれ、合成は成功しているのに**納品先には何も無い**状態になる。
    #   しかも合成側は同じ相対パスで読めてしまうので、検査もすり抜ける。
    out_path = str(Path(out_path).resolve())
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    global _iro_ng
    if VC.ENGINE == "irodori" and not _iro_ng:
        from runner import iro
        for i in (1, 2):
            try:
                # 種は1が基準（聴き比べで決めた値）。作り直しの時だけ、ずらしたぶん足す
                iro.synth(_fix_yomi(text, kakko=True), out_path, corner or "", 1 + seed - SEED)
                print(f"  [{corner or '既定'}] 新しい声（{Path(iro._model).name}）seed={1 + seed - SEED}", flush=True)
                return out_path
            except Exception as e:
                print(f"  ⚠ 新しい声に失敗（{i}回目） {corner}: {type(e).__name__}: {e}", file=sys.stderr)
        _iro_ng = True
        print("::warning title=★新しい声が使えなかった::この回の残りは、いままでの声で作った")
    ref_wav, ref_text = REF_BY_CORNER.get(corner or "", REF_DEFAULT)
    # ★★どの参照音声を使ったかを必ず残す（2026-09-05 追加）。
    #   これが無かったせいで「本番だけニュースのテンションが上がっていない」に
    #   気づけなかった。ローカルには同じログがあり、本番だけ無音だった。
    #   ⚠ 設定は**使われたことをログに出して初めて確認できる**。
    #     定義しただけでは、届いているかどうか分からない。
    print(f"  [{corner or '既定'}] 参照音声={Path(ref_wav).name} "
          f"speed={speed} split={SPLIT_METHOD} seed={seed} parallel={PARALLEL_INFER}",
          flush=True)
    tts = get_tts()
    # ★★プロセス内の最初の1本は捨てる（2026-09-05 実測）。
    #   同じseed・parallel_infer=False でも**1回目だけ結果が違う**。
    #     1回目 10.33秒 / 2回目 8.41秒 / 3回目 8.41秒（後2つはバイト一致）
    #   捨て合成後は 0.25→8.41 / 0.35→8.51 / 0.50→8.66 と、間の差が素直に出る。
    #   ⚠ これが無いと本番は **talk1（1本目）だけ別の土俵**で作られ、
    #     A/B比較も「設定の差」でなく「1回目かどうか」を聴くことになる。
    #   ★同じ経路で焼く。別の呼び方をするとウォームアップになっていない。
    #   ⚠ 先にフラグを立てる（再帰で無限に潜らないため）。
    global _warmed
    if not _warmed:
        _warmed = True
        import tempfile
        try:
            synth("あ。", os.path.join(tempfile.gettempdir(), "kozue_warmup.wav"),
                  corner=corner, speed=speed)
        except Exception as e:     # 捨て合成が落ちても本番は止めない
            print(f"  ⚠ ウォームアップに失敗（続行）: {e}", file=sys.stderr)
    sr, audio = next(tts.run({
        "text": _fix_yomi(text), "text_lang": "ja",
        "ref_audio_path": str(ref_wav), "prompt_text": ref_text, "prompt_lang": "ja",
        "top_k": 5, "top_p": 1, "temperature": 1,
        "text_split_method": SPLIT_METHOD, "speed_factor": speed,
        "fragment_interval": FRAGMENT_INTERVAL,
        "return_fragment": False, "parallel_infer": PARALLEL_INFER,
        # ★seedを固定しないと同じ台本でも毎回違う音が出る（既定 -1 ＝ランダム）。
        #   ローカルと同じ値にすること。voice_config.py が正本。
        "seed": seed,
    }))
    sf.write(out_path, audio, sr)
    return out_path
