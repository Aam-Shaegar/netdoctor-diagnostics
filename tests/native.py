import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from release.package import initialize
from release.paths import flags, inspect
from tests.budget import measure
from tests.decisions import scenario
from tests.first_signal import measurements
from tests.installers import exercise
from tests.updates import run


def publish(heading, results):
    content = json.dumps(results, indent=2, ensure_ascii=True)
    print(content, flush=True)
    if os.getenv("GITHUB_ACTIONS") == "true":
        keys = (
            "pairs",
            "max_abs_error",
            "inference_us_p95",
            "e8_webview",
            "update_rollback",
            "duration_target",
            "first_response_seconds",
            "cpu_seconds",
            "main_cpu_seconds",
            "render_suspends",
            "render_restores",
            "cpu_percent_of_one_core",
            "job_total_processes",
            "job_active_after_exit",
            "meets_local_budgets",
            "http_bytes_both_directions",
            "p95_under_60_seconds",
        )
        measured = [f"{k}={results[k]}" for k in keys if isinstance(results.get(k), (float, int))]
        if measured:
            print("::notice title=NetDoctor::" + " ".join(measured), flush=True)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as file:
            file.write(f"## {heading}\n\n```json\n{content}\n```\n\n")


def main() -> None:
    if sys.platform not in {"darwin", "win32"}:
        raise RuntimeError("Нужна macOS или Windows")
    target = Path(os.environ.get("CARGO_TARGET_DIR", "target")).resolve() / "release"
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Не найден npm")
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        key = directory / "publisher.key"
        initialize(key)
        model = directory / "model"
        subprocess.run([sys.executable, "-m", "ml.train", "--dest", model], check=True)
        env = {
            **os.environ,
            "CARGO_ENCODED_RUSTFLAGS": flags(),
            "ND_RELEASE_PUBLIC_KEY": key.with_suffix(".hex").read_text(),
            "ND_MODEL_PUBLIC_KEY": (model / "public.hex").read_text(),
            "ND_MODEL_BUNDLE": str(model),
        }
        if sys.platform == "darwin":
            config = json.loads(Path("src-tauri/tauri.conf.json").read_bytes())
            env["MACOSX_DEPLOYMENT_TARGET"] = config["bundle"]["macOS"]["minimumSystemVersion"]
        subprocess.run(
            ["cargo", "build", "--locked", "--release", "--bins", "--example", "evaluate"],
            check=True,
            env=env,
        )
        options = [npm, "run", "tauri", "--", "build"]
        if sys.platform == "win32":
            options += ["--no-bundle"]
            application = target / "netdoctor-desktop.exe"
            tool = target / "nd-update.exe"
            example = target / "examples/evaluate.exe"
        else:
            options += ["--bundles", "app"]
            application = target / "bundle/macos/NetDoctor.app"
            tool = target / "nd-update"
            example = target / "examples/evaluate"
        subprocess.run(options, check=True, env=env)
        if sys.platform == "darwin":
            subprocess.run(
                ["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", application],
                check=True,
            )
        for program in ("netdoctor", "nd-model", "nd-update"):
            inspect(target / (program + (".exe" if sys.platform == "win32" else "")))
        run(application, tool, key)
        audit = scenario(target, model)
        print(audit)
        parity = subprocess.check_output(
            [
                sys.executable,
                "-m",
                "ml.verify",
                "--bundle",
                model,
                "--public",
                model / "public.hex",
                "--binary",
                example,
            ],
            env=env,
        )
        result = json.loads(parity)
        print(parity.decode())
        subprocess.run(
            [
                "cargo",
                "build",
                "--locked",
                "--release",
                "-p",
                "netdoctor-desktop",
                "--example",
                "webview",
                "--features",
                "tauri/custom-protocol",
            ],
            env=env,
            check=True,
        )
        view = target / "examples" / ("webview.exe" if sys.platform == "win32" else "webview")
        if sys.platform == "win32":
            os.environ["PATH"] = str(target) + os.pathsep + os.environ["PATH"]
        smoke = json.loads(subprocess.check_output([view], timeout=65))
        assert smoke["runtime"] == "tauri-webview" and smoke["sent"] == 0 and smoke["seconds"] == 0
        assert smoke["initial"] == "insufficient" and smoke["model"] == "scored"
        assert smoke["shadow"] is True and smoke["version"] == result["version"]
        assert smoke["rules"] == result["ruleset"]
        assert smoke["intervals"][0]["gateway"]["missed"] == 18
        publish(
            "Измерения в нативной сборке",
            {
                "os": platform.system(),
                "release": platform.release(),
                "arch": platform.machine(),
                "rules": smoke["rules"],
                "e8_webview": True,
                "model": result["version"],
                "pairs": result["pairs"],
                "max_abs_error": result["max_abs_error"],
                "inference_us_p95": result["duration_us_p95"],
                "decisions": audit["decisions"],
                "e8_transfers": smoke["sent"],
                "update_rollback": True,
                "source": os.environ.get("GITHUB_SHA", "local"),
            },
        )
        if sys.platform == "win32":
            restored = json.loads(subprocess.check_output([view, "restore"], timeout=85))
            assert restored["runtime"] == "tauri-webview" and restored["render_restores"] > 0
            assert restored["intervals"] == smoke["intervals"] and restored["sent"] == 0
            publish("Возврат к E8 после сворачивания окна", restored)
        if os.getenv("ND_INSTALLERS") == "1":
            publish("Проверка комплекта установки", exercise(application, target, key))
        if os.getenv("ND_TRANSFER") == "1":
            from tests.native_transfer import verify

            publish("Повтор разрешённой отправки после потери подтверждения", verify())
        if os.getenv("ND_QUALIFY") != "1" and sys.platform == "win32":
            brief = measure(view, 32, (8711, 8712), webview=True)
            publish("Короткая проверка учёта процессов без оценки часового бюджета", brief)
            assert brief["cpu_scope"] == "windows_job" and not brief["job_active_after_exit"]
        if os.getenv("ND_QUALIFY") == "1":
            os.environ["ND_PROFILE"] = "release"
            latency = measurements()
            publish("Первый результат на локальных узлах", latency)
            assert latency["p95_under_60_seconds"]
            amount = measure(view, 3600, (8711, 8712), webview=True)
            publish("Час фоновой работы, процесс Tauri и байты HTTP", amount)
            assert amount["meets_local_budgets"] and amount["runtime"] == "tauri-webview"
            if sys.platform == "win32":
                assert amount["job_total_processes"] > 1 and not amount["job_active_after_exit"]


if __name__ == "__main__":
    try:
        main()
    except Exception as failure:
        if os.getenv("GITHUB_ACTIONS") == "true":
            frames = []
            for frame in traceback.extract_tb(failure.__traceback__):
                source = Path(frame.filename)
                if source.parent.name == "tests" and re.fullmatch(r"[a-z0-9_]+\.py", source.name):
                    frames.append(f"{source.name}({frame.lineno})")
            kind = type(failure).__name__
            if frames and re.fullmatch("[a-zA-Z0-9_]+", kind):
                print("::error title=NetDoctor::" + kind + " " + " ".join(frames[-6:]), flush=True)
        raise
