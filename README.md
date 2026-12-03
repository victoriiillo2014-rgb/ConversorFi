# Conversor Figaro1K

Herramienta independiente para inspeccionar y convertir particiones Parquet de Figaro1K en una biblioteca local de imágenes, máscaras y metadatos.

## Estado

Primera estructura del proyecto. El conversor inspecciona el esquema real de los Parquet y no presupone nombres fijos de columnas. Antes de importar, muestra las columnas detectadas y permite seleccionar los campos de imagen, máscara y etiqueta.

## Uso

1. Ejecuta `ConversorFigaro1K.exe` (o `python conversor.py` si tienes Python).
2. Selecciona los archivos Parquet de entrenamiento y prueba.
3. Pulsa **Inspeccionar** y revisa el esquema detectado.
4. Selecciona la columna de imagen y, si existen, las columnas de máscara y etiqueta.
5. Elige una carpeta de destino y pulsa **Convertir**.

Los archivos originales Parquet no se modifican. La salida se crea en una carpeta nueva elegida por el usuario.

## Dependencias de desarrollo

```bash
pip install -r requirements.txt
python conversor.py
```

## Compilar para Windows

El workflow `.github/workflows/build-windows.yml` compila el ejecutable con PyInstaller. Puede lanzarse manualmente desde la pestaña Actions.

## Formatos

El lector usa PyArrow para inspeccionar Parquet. Admite columnas binarias y estructuras habituales de datasets de Hugging Face (por ejemplo, objetos con `bytes` y `path`). Si el dataset tiene un esquema diferente, la inspección permite elegir campos sin asumir su estructura.

## Licencia y procedencia

Este repositorio contiene únicamente el conversor, no las fotografías ni las máscaras de Figaro1K. La herramienta no concede derechos sobre el dataset. Comprueba las condiciones de uso y redistribución del conjunto original antes de utilizar sus imágenes, especialmente en proyectos comerciales o de publicación.
