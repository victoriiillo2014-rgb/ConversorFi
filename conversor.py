from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import threading
import traceback
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_TITLE = "Conversor Figaro1K"


def safe_name(value: Any, fallback: str) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9._-]+", "-", text).strip("-._")
    return text[:80] or fallback


def nested_value(value: Any, key_path: str) -> Any:
    current = value
    for part in key_path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif hasattr(current, "as_py"):
            current = current.as_py()
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return None
        else:
            return None
    return current


def discover_fields(schema: Any) -> list[str]:
    fields: list[str] = []

    def walk(item: Any, prefix: str = "") -> None:
        try:
            children = list(item)
        except TypeError:
            return
        for child in children:
            name = f"{prefix}.{child.name}" if prefix else child.name
            fields.append(name)
            if getattr(child, "type", None) is not None and getattr(child.type, "num_fields", 0):
                walk(child.type, name)

    walk(schema)
    return fields


def extract_payload(value: Any) -> tuple[bytes | None, str | None]:
    """Return bytes and a useful source suffix from common HF image structs."""
    if value is None:
        return None, None
    if hasattr(value, "as_py"):
        value = value.as_py()
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, bytes):
        return value, None
    if isinstance(value, dict):
        raw = value.get("bytes")
        if isinstance(raw, memoryview):
            raw = raw.tobytes()
        if isinstance(raw, bytes):
            return raw, value.get("path")
        # Some datasets store an encoded image under another binary key.
        for key, candidate in value.items():
            if isinstance(candidate, (bytes, bytearray, memoryview)):
                return bytes(candidate), value.get("path")
        return None, value.get("path")
    if isinstance(value, (bytearray,)):
        return bytes(value), None
    return None, None


def image_extension(data: bytes, source_path: str | None = None) -> str:
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "PNG").lower()
        return ".jpg" if fmt in ("jpeg", "jpg") else "." + fmt
    except Exception:
        suffix = Path(source_path or "").suffix.lower()
        return suffix if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff") else ".bin"


def write_image(data: bytes, folder: Path, stem: str, source_path: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (stem + image_extension(data, source_path))
    target.write_bytes(data)
    return target


def inspect_parquet(path: str) -> tuple[int, list[str], dict[str, str]]:
    import pyarrow.parquet as pq
    parquet = pq.ParquetFile(path)
    schema = parquet.schema_arrow
    fields = discover_fields(schema)
    types = {name: str(schema.field(name.split(".")[0]).type) for name in fields}
    return parquet.metadata.num_rows, fields, types


def jsonable(value: Any) -> Any:
    if hasattr(value, "as_py"):
        value = value.as_py()
    if isinstance(value, bytes):
        return {"type": "binary", "length": len(value)}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def convert_files(parquet_paths: list[str], output_dir: str, image_field: str,
                  mask_field: str = "", label_field: str = "",
                  progress=None, log=None) -> dict[str, Any]:
    import pyarrow.parquet as pq

    root = Path(output_dir)
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(
            f"La carpeta de destino no está vacía: {root}. "
            "Elige una carpeta nueva para no sobrescribir datos."
        )
    root.mkdir(parents=True, exist_ok=True)
    images_dir = root / "Originales"
    masks_dir = root / "Mascaras"
    labels_dir = root / "Etiquetas"
    metadata_dir = root / "Metadatos"
    for folder in (images_dir, masks_dir, labels_dir, metadata_dir):
        folder.mkdir(parents=True, exist_ok=True)
    metadata_path = metadata_dir / "registros.jsonl"
    labels_path = labels_dir / "etiquetas.jsonl"
    seen: set[str] = set()
    report = {"rows_read": 0, "images_written": 0, "masks_written": 0,
              "duplicates": 0, "missing_images": 0, "errors": []}
    total = sum(pq.ParquetFile(p).metadata.num_rows for p in parquet_paths)
    done = 0

    with metadata_path.open("w", encoding="utf-8") as metadata_file, labels_path.open("w", encoding="utf-8") as labels_file:
        for parquet_path in parquet_paths:
            parquet = pq.ParquetFile(parquet_path)
            partition = safe_name(Path(parquet_path).stem.split("-")[0], "part")
            for batch in parquet.iter_batches(batch_size=32):
                data = batch.to_pylist()
                for local_index, row in enumerate(data):
                    report["rows_read"] += 1
                    index = done + 1
                    try:
                        raw_image, image_source = extract_payload(nested_value(row, image_field))
                        if not raw_image:
                            report["missing_images"] += 1
                            raise ValueError("No se encontró contenido binario en el campo de imagen")
                        digest = hashlib.sha256(raw_image).hexdigest()
                        if digest in seen:
                            report["duplicates"] += 1
                            done += 1
                            if progress:
                                progress(done, total)
                            continue
                        seen.add(digest)
                        stem = f"{partition}_{index:05d}"
                        image_path = write_image(raw_image, images_dir, stem, image_source)
                        report["images_written"] += 1

                        mask_relative = None
                        if mask_field:
                            raw_mask, mask_source = extract_payload(nested_value(row, mask_field))
                            if raw_mask:
                                mask_path = write_image(raw_mask, masks_dir, stem, mask_source)
                                mask_relative = str(mask_path.relative_to(root)).replace("\\", "/")
                                report["masks_written"] += 1

                        record = {
                            "id": stem,
                            "partition": partition,
                            "source_parquet": Path(parquet_path).name,
                            "source_row": index,
                            "image": str(image_path.relative_to(root)).replace("\\", "/"),
                            "mask": mask_relative,
                            "label": jsonable(nested_value(row, label_field)) if label_field else None,
                            "sha256": digest,
                        }
                        metadata_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                        labels_file.write(json.dumps(
                            {"id": stem, "label": record["label"]},
                            ensure_ascii=False
                        ) + "\n")
                    except Exception as exc:
                        report["errors"].append({"file": Path(parquet_path).name, "row": index, "error": str(exc)})
                        if log:
                            log(f"Fila {index}: {exc}")
                    done += 1
                    if progress:
                        progress(done, total)

    report["total_rows"] = total
    report_path = metadata_dir / "informe.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (metadata_dir / "informe.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["archivo", "fila", "error"])
        for item in report["errors"]:
            writer.writerow([item["file"], item["row"], item["error"]])
    manifest = {
        "library": "Figaro1K",
        "format_version": 1,
        "image_directory": "Originales",
        "mask_directory": "Mascaras",
        "label_directory": "Etiquetas",
        "metadata_directory": "Metadatos",
        "metadata_file": "Metadatos/registros.jsonl",
        "labels_file": "Etiquetas/etiquetas.jsonl",
        "source_parquet_files": [Path(p).name for p in parquet_paths],
        "selected_fields": {
            "image": image_field,
            "mask": mask_field or None,
            "label": label_field or None,
        },
        "label_values_are_preserved_raw": True,
        "mask_field_selected": bool(mask_field),
    }
    (metadata_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("760x570")
        self.minsize(620, 480)
        self.train_path = tk.StringVar()
        self.test_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.image_field = tk.StringVar()
        self.mask_field = tk.StringVar()
        self.label_field = tk.StringVar()
        self.status = tk.StringVar(value="Selecciona los Parquet y pulsa Inspeccionar.")
        self.fields: list[str] = []
        self._build()

    def _build(self):
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Conversor Figaro1K", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Inspecciona los Parquet y exporta imágenes, máscaras y etiquetas sin modificar los originales.").pack(anchor="w", pady=(2, 12))
        self._file_row(frame, "Train Parquet", self.train_path)
        self._file_row(frame, "Test Parquet", self.test_path)
        self._file_row(frame, "Carpeta de salida", self.output_path, directory=True)
        ttk.Button(frame, text="Inspeccionar archivos", command=self.inspect).pack(anchor="w", pady=8)
        fields = ttk.LabelFrame(frame, text="Campos detectados (elige según la vista previa)", padding=10)
        fields.pack(fill="x", pady=6)
        self._combo_row(fields, "Imagen", self.image_field)
        self._combo_row(fields, "Máscara (opcional)", self.mask_field, optional=True)
        self._combo_row(fields, "Etiqueta (opcional)", self.label_field, optional=True)
        self.progress = ttk.Progressbar(frame, mode="determinate")
        self.progress.pack(fill="x", pady=(12, 4))
        ttk.Label(frame, textvariable=self.status, wraplength=700).pack(anchor="w")
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=12)
        ttk.Button(buttons, text="Convertir", command=self.convert).pack(side="left")
        ttk.Button(buttons, text="Cerrar", command=self.destroy).pack(side="right")

    def _file_row(self, parent, label, variable, directory=False):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=19).pack(side="left")
        ttk.Entry(row, textvariable=variable).pack(side="left", fill="x", expand=True, padx=6)
        def choose():
            value = filedialog.askdirectory() if directory else filedialog.askopenfilename(filetypes=[("Parquet", "*.parquet"), ("Todos", "*.*")])
            if value:
                variable.set(value)
        ttk.Button(row, text="Elegir…", command=choose).pack(side="right")

    def _combo_row(self, parent, label, variable, optional=False):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=20).pack(side="left")
        combo = ttk.Combobox(row, textvariable=variable, values=[], state="readonly")
        combo.pack(side="left", fill="x", expand=True)
        if optional:
            combo.set("")

    def inspect(self):
        paths = [p for p in (self.train_path.get(), self.test_path.get()) if p]
        if not paths:
            messagebox.showwarning(APP_TITLE, "Selecciona al menos un archivo Parquet.")
            return
        try:
            import pyarrow.parquet as pq
            all_fields = []
            details = []
            for path in paths:
                count, fields, _ = inspect_parquet(path)
                details.append(f"{Path(path).name}: {count} filas")
                all_fields.extend(fields)
            self.fields = list(dict.fromkeys(all_fields))
            for child in self.winfo_children():
                pass
            combos = [w for w in self._walk(self) if isinstance(w, ttk.Combobox)]
            for combo in combos:
                combo["values"] = [""] + self.fields
            # Choose likely image fields, but leave the choice visible/editable.
            likely = next((f for f in self.fields if any(x in f.lower() for x in ("image", "photo", "picture"))), self.fields[0] if self.fields else "")
            self.image_field.set(likely)
            messagebox.showinfo("Inspección", "\n".join(details) + "\n\nCampos:\n" + "\n".join(self.fields))
            self.status.set(f"Inspección completada: {len(self.fields)} campos detectados.")
        except Exception as exc:
            messagebox.showerror("No se pudo inspeccionar", str(exc))

    def _walk(self, widget):
        for child in widget.winfo_children():
            yield child
            yield from self._walk(child)

    def convert(self):
        paths = [p for p in (self.train_path.get(), self.test_path.get()) if p]
        if not paths or not self.output_path.get() or not self.image_field.get():
            messagebox.showwarning(APP_TITLE, "Selecciona Parquet, carpeta de salida e imagen; después inspecciona.")
            return
        if not messagebox.askyesno(APP_TITLE, "Se crearán Originales/, Mascaras/, Etiquetas/ y Metadatos/ en la carpeta elegida. La carpeta debe estar vacía. ¿Continuar?"):
            return
        self.progress["value"] = 0
        self.status.set("Convirtiendo…")
        def log(message):
            self.after(0, lambda: self.status.set(message))
        def progress(done, total):
            self.after(0, lambda: self._set_progress(done, total))
        def worker():
            try:
                result = convert_files(paths, self.output_path.get(), self.image_field.get(),
                                       self.mask_field.get(), self.label_field.get(), progress, log)
                self.after(0, lambda: messagebox.showinfo("Conversión terminada",
                    f"Filas: {result['rows_read']}\nImágenes: {result['images_written']}\nMáscaras: {result['masks_written']}\nDuplicados: {result['duplicates']}\nErrores: {len(result['errors'])}"))
                self.after(0, lambda: self.status.set("Conversión terminada. Revisa informe.json e informe.csv."))
            except Exception:
                detail = traceback.format_exc()
                self.after(0, lambda: messagebox.showerror("Error", detail))
                self.after(0, lambda: self.status.set("La conversión no pudo completarse."))
        threading.Thread(target=worker, daemon=True).start()

    def _set_progress(self, done, total):
        self.progress["maximum"] = max(total, 1)
        self.progress["value"] = done
        self.status.set(f"Procesando: {done}/{total}")


if __name__ == "__main__":
    App().mainloop()
