# -*- coding: utf-8 -*-
"""台本生成（GitHub Actions版）。2026-09-05

★ローカルは `claude -p`（Claude CodeのCLI）を叩いていたが、本番のランナーには
  CLIが無い。**Anthropic APIを直接叩く**形に置き換える。出す指示（プロンプト）は同じ。

★モデルは **claude-sonnet-5-6**（2026-12-25 nordw決定。同じ材料で書かせた 5 と 5.6 を読みくらべて選んだ）。
  effort は指定しない＝5.6 の既定の medium（5 の既定は high だった）。
  ⚠ ここを勝手に上げ下げしない。台本の口調は耳判定で詰めてきたもので、
    モデルを変えると出力の癖が変わる。変えるなら聴き比べてから。

★長い出力になるので**ストリーミング**で受ける（タイムアウトを避けるため）。
"""
import os
import sys
import time

MODEL = "claude-sonnet-5-6"
# ★8000だと足りなかった（2026-09-05 本番1回目で実際に切れた）。
#   7ブロックの日本語台本で出力6600トークン超。占いが尻切れ、エンディングが丸ごと消えた。
#   ⚠ しかも「===SEGMENT: があるか」しか見ていなかったので**切れた台本がそのまま通った**。
#   日本語はトークンを食うので、余裕を持たせる。
# ★★★2026-09-18: 16000では足りず、**2日続けて打ち切られてフォールバック台本が放送された**
#   （9/16・9/17。出力ちょうど16000トークンで停止）。
#   ⚠ 原因は台本が長いからではない。**thinkingのトークンが出力に含まれる**。
#     実測 9/15: 台本は1720字しかないのに **出力11522トークン**＝8割がthinking。
#     9/14にCOMMON_RULESへルールを3つ足した（語尾・曲名・募集の前倒し）ぶん
#     考える量が増えて、16000に当たるようになった。
#   ★effortは触らない（台本の口調は耳判定で詰めたもの。変えると癖が変わる）。
#     **枠だけ広げる。** ストリーミングで受けているのでタイムアウトの心配はない。
# ★★2026-09-18 再検証: 同じ日の同じ台本で出力が 6571 / 13098 / **19092** トークンとブレた
#   （thinkingの量が回ごとに違う）。32000 の6割まで来る回がある＝運が悪いと当たる。
#   ストリーミングなので枠を広げるコストは無い。**上限に当たる事故だけ**を消す。
MAX_TOKENS = 64000

# ★台本に必ず入っていないといけないブロック。1つでも欠けたら失敗扱いにする。
#   欠けたまま通すと、その日は**そのコーナーが無い番組**が納品される。
#   1回目はエンディング無しの番組がR2に上がった（ワークフローは緑のまま）。
REQUIRED = ("talk1", "traffic", "sa", "news", "mail_fb", "uranai", "ending")


def generate(prompt: str, log=None) -> str:
    """台本を返す。`===SEGMENT:` が無ければ失敗として例外を投げる
    （呼び元がフォールバック台本へ倒せるように）。"""
    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY が無い")

    client = anthropic.Anthropic()
    t0 = time.time()
    with client.messages.stream(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        msg = stream.get_final_message()
    text = "".join(b.text for b in msg.content if b.type == "text")

    # ★★打ち切られていないか必ず見る（2026-09-05 実際に踏んだ）。
    #   max_tokens に当たると**文の途中で終わる**のに、例外にも何にもならない。
    #   「===SEGMENT: が1つでもあるか」だけでは、切れた台本を止められない。
    if msg.stop_reason == "max_tokens":
        raise RuntimeError(
            f"台本が max_tokens({MAX_TOKENS}) で打ち切られた"
            f"（出力{msg.usage.output_tokens}トークン）。フォールバックへ倒す")

    dt = time.time() - t0
    info = (f"台本生成 {dt:.0f}秒 "
            f"入力{msg.usage.input_tokens} 出力{msg.usage.output_tokens}トークン")
    print(info, flush=True)
    if log:
        log.info(info)

    # ★ブロックが全部そろっているかも見る。「切れていない」と「全部ある」は別の条件で、
    #   モデルがコーナーを丸ごと飛ばすこともある。パスAのときだけ検査する
    #   （パスBは mail だけを作るので REQUIRED を満たさない）。
    if "===SEGMENT: talk1===" in text:
        missing = [k for k in REQUIRED if f"===SEGMENT: {k}===" not in text]
        if missing:
            raise RuntimeError(f"台本にブロックが足りない: {missing}。フォールバックへ倒す")

    if "===SEGMENT:" not in text:
        raise RuntimeError(f"台本の形式が違う（先頭300字）: {text[:300]!r}")
    return text


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(generate(sys.stdin.read())[:500])
