"""
src パッケージ。

このディレクトリは Python パッケージとしてではなく、
sys.path に直接追加されるソースルートとして扱われている
（main.py 参照: `sys.path.insert(0, str(Path(__file__).resolve().parent))`）。

そのためプロジェクト内の各モジュールは `from src.config import ...` ではなく
`from config import ...` のようにトップレベルパッケージとしてインポートする。

本ファイルはツール（pytest, mypy, IDE 等）がディレクトリ境界を正しく
認識できるようにするためにのみ存在し、再エクスポートは行わない。
"""