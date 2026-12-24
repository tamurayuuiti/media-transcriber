# media-transcriber

音声・動画・PowerPoint ファイルを GUI から選択し、Faster-Whisper で日本語文字起こしを行うデスクトップアプリケーションです。

---

## 概要

| 項目 | 内容 |
|------|------|
| 言語 | Python 3.11 以上 |
| 文字起こし | Faster-Whisper |
| GUI | CustomTkinter |
| 動画処理 | FFmpeg |
| 対応 OS | Windows / macOS / Linux |

### 主な機能

- 音声・動画ファイルの選択（ダイアログ / ドラッグ&ドロップ）
- PowerPoint に埋め込まれた音声・動画の文字起こし（スライド番号の見出し付き）
- 複数ファイルの一括処理（順次処理）
- GPU 自動検出（CUDA 利用可能な場合は自動で GPU を使用）
- 進捗バー・経過時間・推定残り時間の表示
- UTF-8 TXT 形式での出力
- 同名ファイルの安全な連番保存
- 処理ログ（画面表示 + ファイル保存）

---

## 必要環境

- Python **3.11 以上**
- FFmpeg（動画ファイルを処理する場合）
- （オプション）NVIDIA GPU + CUDA Toolkit（高速処理）

---

## FFmpeg 導入方法

### Windows

```powershell
# winget を使う場合
winget install Gyan.FFmpeg

# または https://ffmpeg.org/download.html からダウンロードして
# bin/ フォルダを PATH に追加
```

### macOS

```bash
brew install ffmpeg
```

### Linux (Ubuntu / Debian)

```bash
sudo apt update && sudo apt install ffmpeg
```

---

## インストール

### 1. リポジトリをクローン

```bash
git clone <repository_url>
cd media-transcriber
```

### 2. 仮想環境を作成（推奨）

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

### 3. 依存ライブラリをインストール

```bash
pip install -r requirements.txt
```

### 4.【GPU 使用の場合】PyTorch CUDA 版をインストール

CPU のみの場合はこの手順は不要です。

```bash
# CUDA 12.x の場合（https://pytorch.org/ で環境を確認してください）
pip install torch --index-url https://download.pytorch.org/whl/cu121
```

---

## 実行方法

プロジェクトルート（`media-transcriber/`）から実行してください。

```bash
python src/main.py
```

初回起動時は Whisper モデル（デフォルト: `medium`）のダウンロードが行われます（約 1.5GB）。

入力ファイルは `input/` フォルダに置いておくと、ファイル選択ダイアログの初期表示先になります（必須ではありません）。

---

## Google Colab で実行する

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/tamurayuuiti/media-transcriber/blob/main/tools/colab/transcription_colab.ipynb)

手元に GPU がない場合は、上のボタンから[ノートブック](tools/colab/transcription_colab.ipynb)を Colab で開き、上から順に実行します。

- コードは GitHub から自動で取得します。
- 音声ファイルと PowerPoint ファイルを選択できます。PowerPoint は動画への変換や編集制限の解除をせず、そのままアップロードしてください。
- 結果は TXT をまとめた ZIP でダウンロードします。

---

## 対応ファイル形式

| 種別 | 拡張子 |
|------|--------|
| 音声 | `.mp3` `.wav` `.m4a` `.flac` `.aac` `.ogg` |
| 動画 | `.mp4` `.mov` `.mkv` `.avi` `.webm` |
| スライド | `.pptx` `.ppsx` |

### スライドの扱い

- 埋め込まれた音声・動画をスライド順に文字起こしし、1 つの TXT にまとめます。
- 編集制限付きのファイルも、解除せずにそのまま処理できます。「開くパスワード」付きのファイルは対象外です。
- 非表示スライド、音声のない動画、外部リンクのメディア、画面切り替えの効果音は対象外です。
- PowerPoint 上でトリミングした音声は、トリミング前の全体を文字起こしします。

---

## ディレクトリ構成

```
media-transcriber/
├── .venv/                          # 仮想環境（gitignore 対象）
│
├── src/
│   ├── main.py                     # エントリーポイント
│   │
│   ├── config/
│   │   └── settings.py             # 設定クラス・定数管理
│   │
│   ├── core/
│   │   ├── audio_extractor.py      # FFmpeg 音声抽出
│   │   ├── slide_media_extractor.py # スライド内の音声・動画の取り出し
│   │   ├── transcriber.py          # Faster-Whisper 文字起こし
│   │   └── pipeline.py             # 処理パイプライン（UI 非依存）
│   │
│   ├── gui/
│   │   ├── app.py                  # メインウィンドウ
│   │   ├── file_list_panel.py      # ファイル一覧パネル
│   │   └── progress_panel.py       # 進捗・ステータスパネル
│   │
│   ├── writers/
│   │   ├── factory.py              # Writer ファクトリ
│   │   ├── base_writer.py          # 出力ライター抽象基底クラス
│   │   └── txt_writer.py           # TXT 形式出力
│   │
│   └── utils/
│       ├── logger.py               # ログ設定
│       └── file_utils.py           # ファイル操作ユーティリティ
│
├── tests/                          # テスト（python -m unittest discover -s tests）
├── input/                          # 入力ファイル置き場（任意）
├── output/                         # 文字起こし結果保存先（自動生成）
│   └── transcriber.log             # 実行ログ
│
├── requirements.txt
├── README.md
└── .gitignore
```

---

## 設定変更

`src/config/settings.py` の `AppSettings` を変更することで設定を調整できます。

```python
@dataclass
class AppSettings:
    model_size: WhisperModelSize = "medium"   # モデルサイズ
    output_dir: Path = ...                     # 出力先（デフォルト: media-transcriber/output）
    output_format: OutputFormat = "txt"        # 出力形式
    device: Literal["auto", "cuda", "cpu"] = "auto"  # デバイス
    language: str = "ja"                       # 言語
    beam_size: int = 5                         # ビームサーチサイズ
```

### モデルサイズの目安

| モデル | VRAM 目安 | 精度 | 速度 |
|--------|----------|------|------|
| `small` | ~2GB | 中 | 普通 |
| `medium` | ~5GB | 高（**デフォルト**） | やや遅い |
| `large-v3` | ~10GB | 最高 | 遅い |

---

## 出力形式の追加方法

将来的に SRT / VTT / JSON を追加する場合：

1. `src/writers/` に新しいライタークラスを作成（`BaseWriter` を継承）
2. `src/writers/__init__.py` の `_WRITER_REGISTRY` に登録
3. `src/config/settings.py` の `OutputFormat` 型に追加

---

## 使用ライブラリ

| ライブラリ | 用途 | ライセンス |
|-----------|------|-----------|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | 音声文字起こし | MIT |
| [customtkinter](https://github.com/TomSchimansky/CustomTkinter) | モダン GUI | MIT |
| [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) | ドラッグ&ドロップ | MIT |
| FFmpeg（外部ツール） | 動画から音声抽出 | LGPL |