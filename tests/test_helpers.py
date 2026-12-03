import io
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from conversor import convert_files, extract_payload, safe_name


class HelperTests(unittest.TestCase):
    def test_extract_binary(self):
        self.assertEqual(extract_payload(b"abc"), (b"abc", None))

    def test_extract_huggingface_struct(self):
        self.assertEqual(extract_payload({"bytes": b"img", "path": "a.png"}), (b"img", "a.png"))

    def test_safe_name(self):
        self.assertEqual(safe_name("Straight Hair", "fallback"), "straight-hair")

    def test_export_creates_motor_library_layout_and_preserves_label(self):
        buffer = io.BytesIO()
        Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
        image_bytes = buffer.getvalue()

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "train.parquet"
            output = base / "Figaro1K"
            table = pa.Table.from_pylist([{
                "image": {"bytes": image_bytes, "path": "sample.png"},
                "mask": {"bytes": image_bytes, "path": "mask.png"},
                "label": 3,
            }])
            pq.write_table(table, source)

            report = convert_files([str(source)], str(output), "image", "mask", "label")

            self.assertEqual(report["images_written"], 1)
            self.assertEqual(report["masks_written"], 1)
            self.assertTrue((output / "Originales").is_dir())
            self.assertTrue((output / "Mascaras").is_dir())
            self.assertTrue((output / "Etiquetas" / "etiquetas.jsonl").is_file())
            self.assertTrue((output / "Metadatos" / "manifest.json").is_file())
            label = json.loads((output / "Etiquetas" / "etiquetas.jsonl").read_text(encoding="utf-8"))
            self.assertEqual(label["label"], 3)
            manifest = json.loads((output / "Metadatos" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["library"], "Figaro1K")
            self.assertTrue(manifest["label_values_are_preserved_raw"])

    def test_export_refuses_non_empty_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "not-empty"
            output.mkdir()
            (output / "keep.txt").write_text("do not overwrite", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                convert_files([], str(output), "image")
            self.assertEqual((output / "keep.txt").read_text(encoding="utf-8"), "do not overwrite")


if __name__ == "__main__":
    unittest.main()
