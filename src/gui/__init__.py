"""
gui パッケージ。

CustomTkinter ベースの GUI 層。UI 表示と core パッケージへの橋渡しのみを担う。

エントリーポイントからは `from gui.app import App` のように明示的にインポートする。
このパッケージは再エクスポートを行わない（理由は本ファイル末尾のコメント参照）。
"""

# このパッケージを意図的に空にしている理由:
#
# gui パッケージは customtkinter に依存しており、CLI / Web API 化した際には
# 一切利用されない。__init__.py で何かを再エクスポートしてしまうと、
# `import gui` または `from gui import X` を行った時点で customtkinter の
# import が走り、GUI を必要としない実行コンテキスト（将来の CLI エントリ
# ポイントや単体テスト）にまで余計な依存を強制してしまう。
#
# main.py が `from gui.app import App` と明示的にサブモジュールを指定して
# いるのも、必要な箇所でのみ customtkinter 依存を発生させるためである。