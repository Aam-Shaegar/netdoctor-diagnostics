import gzip
import shutil
import subprocess
from pathlib import Path


def save_images(aliases: list[str], output: Path) -> None:
    with subprocess.Popen(["docker", "image", "save", *aliases], stdout=subprocess.PIPE) as export:
        if export.stdout is None:
            raise RuntimeError("Упаковка не запущена")
        with (
            output.open("xb") as stream,
            gzip.GzipFile(
                filename="", fileobj=stream, mode="wb", compresslevel=5, mtime=0
            ) as writer,
        ):
            shutil.copyfileobj(export.stdout, writer, 1024 * 1024)
        if export.wait() != 0:
            raise RuntimeError("Проверка экспорта Docker завершилась ошибкой")
