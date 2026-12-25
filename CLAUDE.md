# グラフのデジタイズ(P-115)の決まり

Graphica のプラグイン。図の画像から数値を読み取り、本体のデータセットにする。使うフックは `register_menu_action` だけ。

- 開発ハブ(Artifact): https://claude.ai/artifact/GZ3LTLJjbxj1LQsAhZFg2o(共通ルール、API 早見表、この項目の状態)
- 本体のガイド: Graphica の `Graphica_project/docs/plugin_development.md`

## 作業の範囲

- このリポジトリ専用。ほかのプラグインと Graphica 本体は変更しない(本体への書き込みは、進捗表の1行、
  `docs/plugin_index.json` の1行、Wiki の「プラグイン一覧」だけ)。
- 足りない拡張点は、ユーザーの了承を得て本体の Issue に書き、ハブの note に残す。

## 開発

- 環境: `python -m venv .venv` に、`graphica-plot>=2.8,<3` と `requirements-dev.txt` を入れる。
- テスト: `bash scripts/run_tests.sh`(ファイルごとに別プロセスで並列)。zip: `python scripts/build_zip.py --all`。
- README の画面写真: `python scripts/screenshot.py`(docs/ に全部出るので、使う `auto.png` だけ残す)。
- 使えるのは本体が同梱するものだけ(PySide6 / matplotlib / numpy / pandas / scipy と標準ライブラリ)。
- プラグイン内は相対 import。本体から import してよいのは `graphica.plugin` / `.testing` / `.ui` だけ。
- WebPlotDigitizer(AGPL)などのコードは流用しない。考え方の参考だけ。
- 論文の図をリポジトリに入れない。テストの図は `tests/figures.py` で matplotlib から作る(答えが分かる)。

## 作り

| ファイル | 役割 |
|---|---|
| `calibrate.py` | 画像の位置と図の座標の換算、数値の読み取り(numpy だけ) |
| `extract.py` | 色の差、枠さがし、線の追跡、マーカーの中心(numpy / scipy だけ) |
| `figure.py` | 1枚の図の中身(state)と元に戻す操作、JSON。Qt にも本体にも依存しない |
| `images.py` | 画像の読み込み(PNG と JPEG は元のバイト列のまま持つ) |
| `editor.py` | 開いている図・モード・選択・自動抽出の途中の結果。画面の部品はこれだけを見る |
| `canvas.py` / `sidebar.py` / `window.py` | 画像と拡大鏡 / 右の欄 / ウィンドウ、送る、プロジェクトへの保存 |
| `datasets.py` | 本体に渡す Dataset |
| `buttons.py` / `taskbar.py` / `settings.py` | P-310(NMR パック)からのコピー |

- 点は画像の位置(画素の中心が k + 0.5)で持つ。較正を直すと、読み取った値も直る。
- state は書き換えずに作り直す。項目を足すときは `Figure.from_dict` で既定値を補う。
- 自動抽出の設定(`auto`)と、送ったデータセットの id(`sent`)は、元に戻す操作の対象にしない。
- 出典は `provenance` の `operation` に文で入れる(本体は知らない operation をそのまま履歴に出す)。
  `source_file` には入れない(本体の「再読み込み」が画像を表として開こうとする)。
- `format` が新しいプロジェクトのデータは読まず、上書きもしない。

## 自動抽出の方式

- 色の差は CIELAB の ΔE。クリックした所の近くで、背景からいちばん遠い色を取る(線の縁のにじみを避ける)。
- 線: 列ごとの同じ色のかたまりから、左右のつながりがいちばん滑らかな組を動的計画法で選び、重み付きの中心を取る。
  鋭い山と谷では、縦に長く塗られた列の端を取り、頂点の高さを保つ。
- マーカー: 内側の深さ(距離変換)で分ける。重なった印と、同じ色の線でつながった印も分けられる。十字や小さな点は、かたまりごとに1つ。
- テストの図での誤差(線からの距離)は、実線で最大 0.25 画素、破線と点線の切れ端で最大 0.97 画素。マーカーの中心は 0.6 画素以内
  (同じ色の線でつながった印は1画素、重なった印は2画素まで)。4000×2800 画素で1〜2秒(GUI スレッド)。
  画像は長い辺を 4000 画素までに縮める。
- matplotlib は同じ大きさの印を画素の格子に丸めて描く(最大1画素のずれ)。テストの図では大きさを少し変えて避けている。

## v1.0 の範囲(2026-12-24 ユーザー決定)

- 手動の点と、色指定の自動抽出(線・マーカーの両方)。
- 線形軸と対数軸。傾いた図の較正(画像は回さず、4点から換算する。明示のスイッチで、既定はオフ)。
- 画像・較正・点はプロジェクト(.gra)に保存(api_version 2.3)。
- 推奨どおりに決めたこと: 画像は開く・貼り付け・ドラッグ&ドロップの3通り。データセット名は系列名、列名は軸の名前。

## 見送ったこと・次の版の候補

- 日付軸、エラーバー(ユーザー判断で次の版)。遠近のゆがみ、極座標、三角図。

## 現状

- 2026-12-24: v1.0.0 をリリース(https://github.com/STsuruga/graphica-plugin-digitizer/releases/tag/v1.0.0)。
  PyPI の 2.8.1 で CI 通過(101 件)。Releases の 2.8.1 の exe(Windows)で、導入・抽出・送信・Undo・更新・保存と復元・終了を自動操作で確認。
  本体の進捗表と `docs/plugin_index.json`(STsuruga/Graphica#181)、Wiki の「プラグイン一覧」に登録済み。
- 2026-12-25: v1.0.1 をリリース(https://github.com/STsuruga/graphica-plugin-digitizer/releases/tag/v1.0.1)。目盛りの値「10³」の読み違いと、似た色の線の
  取り違えを直した。テスト 164 件、本体 2.10.0 でも合格。
- 未確認: macOS、実際の論文の図。
- 新しい版を出したら、進捗表・ハブ・Wiki(表の版とリンク)も更新する。Wiki は push の前に差分を見せて了承を得る。
- 次の版の候補は「見送ったこと」を参照。
