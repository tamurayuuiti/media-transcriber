"""
スライド（PPTX / PPSX）入力のテスト。

実行方法: python -m unittest discover -s tests
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from config.settings import AppSettings
from core.pipeline import TranscriptionPipeline
from core.slide_media_extractor import extract_slide_media_to_temp
from writers import TranscriptionResult, TranscriptionSegment

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NAMESPACES = f'xmlns:p="{P}" xmlns:r="{R}" xmlns:p14="{P14}"'


def wav_bytes(seconds: float) -> bytes:
    """指定した長さの無音 WAV を作る。"""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * int(16000 * seconds))
    return buffer.getvalue()


def rels_xml(targets: dict[str, str]) -> str:
    """関連付け XML を作る。http で始まる参照先は外部リンクにする。"""
    items = "".join(
        f'<Relationship Id="{rel_id}" Type="t" Target="{target}"'
        + (' TargetMode="External"/>' if target.startswith("http") else "/>")
        for rel_id, target in targets.items()
    )
    return f'<Relationships xmlns="{RELS}">{items}</Relationships>'


def media_shape(shape_id: int, rel_id: str) -> str:
    """PowerPoint と同じく、リンク参照と埋め込み参照の両方を持つ図形を作る。"""
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{shape_id}" name="m"/><p:cNvPicPr/><p:nvPr>'
        f'<a:audioFile xmlns:a="a" r:link="link-{rel_id}"/>'
        f'<p:extLst><p:ext uri="x"><p14:media r:embed="{rel_id}"/></p:ext></p:extLst>'
        f"</p:nvPr></p:nvPicPr></p:pic>"
    )


def slide_xml(shapes: str = "", played: tuple[int, ...] = (), attrs: str = "") -> str:
    """スライド XML を作る。played は再生命令に現れる図形 ID の順。"""
    commands = "".join(
        f'<p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr><p:tgtEl>'
        f'<p:spTgt spid="{shape_id}"/></p:tgtEl></p:cBhvr></p:cmd>'
        for shape_id in played
    )
    return (
        f"<p:sld {NAMESPACES} {attrs}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld>"
        f"<p:timing><p:tnLst>{commands}</p:tnLst></p:timing></p:sld>"
    )


class SlideInputTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def build_deck(
        self,
        slides: list[tuple[str, dict[str, str]]],
        media: dict[str, bytes],
        name: str = "deck.pptx",
    ) -> Path:
        """(スライド XML, 関連付け) を表示順に受け取り、PPTX を作る。"""
        path = self.dir / name
        # ファイル名の番号を表示順と逆にし、番号に頼らないことを確かめる
        files = [f"slide{len(slides) - i}.xml" for i in range(len(slides))]
        ids = "".join(
            f'<p:sldId id="{256 + i}" r:id="s{i}"/>' for i in range(len(slides))
        )
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(
                "ppt/presentation.xml",
                f"<p:presentation {NAMESPACES}><p:modifyVerifier/>"
                f"<p:sldIdLst>{ids}</p:sldIdLst></p:presentation>",
            )
            archive.writestr(
                "ppt/_rels/presentation.xml.rels",
                rels_xml({f"s{i}": f"slides/{file}" for i, file in enumerate(files)}),
            )
            for file, (xml, targets) in zip(files, slides):
                archive.writestr(f"ppt/slides/{file}", xml)
                archive.writestr(f"ppt/slides/_rels/{file}.rels", rels_xml(targets))
            for file, data in media.items():
                archive.writestr(f"ppt/media/{file}", data)
        return path

    def test_extracts_in_slide_and_playback_order(self) -> None:
        deck = self.build_deck(
            [
                (slide_xml(media_shape(4, "m")), {"m": "../media/a.wav"}),
                (slide_xml(), {}),
                (
                    slide_xml(
                        media_shape(4, "late") + media_shape(5, "early"), played=(5, 4)
                    ),
                    {"late": "/ppt/media/c.wav", "early": "../media/b.wav"},
                ),
            ],
            {"a.wav": wav_bytes(1), "b.wav": wav_bytes(2), "c.wav": wav_bytes(3)},
        )
        with extract_slide_media_to_temp(deck) as extraction:
            paths = [item.path for item in extraction.media]
            self.assertTrue(all(path.exists() for path in paths))
            self.assertEqual(
                [(m.slide_number, round(m.duration_seconds)) for m in extraction.media],
                [(1, 1), (3, 2), (3, 3)],
            )
            self.assertEqual(extraction.unavailable_slides, ())
        self.assertFalse(any(path.exists() for path in paths))

    def test_skips_hidden_slide_and_reports_linked_media(self) -> None:
        deck = self.build_deck(
            [
                (
                    slide_xml(media_shape(4, "m"), attrs='show="0"'),
                    {"m": "../media/a.wav"},
                ),
                (slide_xml(media_shape(4, "m")), {"m": "../media/a.wav"}),
                (slide_xml(media_shape(4, "m")), {"m": "https://example.com/v"}),
            ],
            {"a.wav": wav_bytes(1)},
        )
        with extract_slide_media_to_temp(deck) as extraction:
            self.assertEqual([m.slide_number for m in extraction.media], [2])
            self.assertEqual(extraction.unavailable_slides, (3,))

    def test_rejects_unusable_files(self) -> None:
        encrypted = self.dir / "encrypted.pptx"
        encrypted.write_bytes(b"\xd0\xcf\x11\xe0 not a zip")
        broken = self.build_deck(
            [(slide_xml(media_shape(4, "m")), {"m": "../media/a.wav"})],
            {"a.wav": b"broken"},
            "broken.pptx",
        )
        silent = self.build_deck([(slide_xml(), {})], {}, "silent.pptx")
        for path, message in (
            (encrypted, "開くパスワード"),
            (broken, "スライド 1"),
            (silent, "見つかりませんでした"),
        ):
            with self.subTest(path.name), self.assertRaisesRegex(ValueError, message):
                with extract_slide_media_to_temp(path):
                    pass

    def test_pipeline_writes_one_text_with_slide_headings(self) -> None:
        deck = self.build_deck(
            [
                (slide_xml(media_shape(4, "m")), {"m": "../media/a.wav"}),
                (slide_xml(media_shape(4, "m")), {"m": "https://example.com/v"}),
                (slide_xml(media_shape(4, "m")), {"m": "../media/b.wav"}),
            ],
            {"a.wav": wav_bytes(2), "b.wav": wav_bytes(2)},
            "deck.ppsx",
        )
        captured: list[TranscriptionResult] = []

        def fake_transcribe(path, segment_progress_callback=None, **_):
            segment_progress_callback(1.0)
            return TranscriptionResult(
                path, "ja", [TranscriptionSegment(0.0, 1.0, path.stem)]
            )

        pipeline = TranscriptionPipeline(
            AppSettings(output_dir=self.dir / "out", device="cpu")
        )
        progress: list[float] = []
        pipeline._callbacks.on_progress = progress.append
        with (
            mock.patch.object(pipeline._transcriber, "load_model"),
            mock.patch.object(pipeline._transcriber, "transcribe", fake_transcribe),
            mock.patch(
                "writers.txt_writer.TxtWriter.write",
                autospec=True,
                side_effect=lambda _, result, path: captured.append(result),
            ),
        ):
            (result,) = pipeline.run([deck])

        self.assertTrue(result.success, result.error_message)
        self.assertIn("スライド 2", result.warning_message)
        self.assertEqual(result.output_path.name, "deck.txt")
        self.assertEqual(
            captured[0].full_text,
            "[スライド 1]\nslide001_01\n\n[スライド 3]\nslide003_01",
        )
        self.assertEqual([s.start for s in captured[0].segments], [0.0, 2.0])
        self.assertEqual(progress, sorted(progress))

    def test_text_without_slides_is_unchanged(self) -> None:
        result = TranscriptionResult(
            Path("a.mp3"),
            "ja",
            [TranscriptionSegment(0, 1, " あ "), TranscriptionSegment(1, 2, "い")],
        )
        self.assertEqual(result.full_text, "あ\nい")


if __name__ == "__main__":
    unittest.main()
