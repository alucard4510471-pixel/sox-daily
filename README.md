# sox-daily

SOX指数（フィラデルフィア半導体指数）とSOXLの市場データを、毎朝（日本時間6:35・7:35）に計算して保存する。

- `latest.txt`：人が読む版
- `latest.json`：機械が読む版
- `history.csv`：1日1行の記録

データ元：Yahoo Finance（日足）。投資助言ではない。

## lab_out/（前例ラボの定番検証）

`standing.py` が作る集計：FOMC・決算（MU・NVDA・AVGO）の前後の値動きを普段と比べた表と、今の相場の形（SOX・NDX の20日線・デッドクロスなど）の前例。

- `lab_out/standing.md`：人が読む版
- `lab_out/standing.json`：機械が読む版
- 米国の取引日の翌朝（日本時間 7:17 ごろ、火〜土）に GitHub Actions（`lab.yml`）が作り直す
- 入っているのは集計（回数・中央値・判定）だけで、生の価格データ（日足）は入れていない
