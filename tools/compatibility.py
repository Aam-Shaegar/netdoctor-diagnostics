import json
import subprocess

BASE = "954f8964df6decee30217684f8f1f88ae57e90a3"
FILE = "docs/api/openapi.json"


def relevant(value):
    if isinstance(value, dict):
        return {
            k: relevant(v)
            for k, v in value.items()
            if k not in {"description", "title", "examples", "example"}
        }
    if isinstance(value, list):
        return [relevant(i) for i in value]
    return value


def response_compatible(before, after, models):
    if relevant(before) == relevant(after):
        return True
    content = before.get("content", {})
    if set(content) != {"application/json"} or set(after.get("content", {})) != set(content):
        return False
    old = content["application/json"]["schema"]
    new = after["content"]["application/json"]["schema"]
    if old.get("$ref") == "#/components/schemas/HTTPValidationError":
        return new.get("$ref") == "#/components/schemas/Problem"
    if old.get("type") != "object" or old.get("properties") or "$ref" not in new:
        return False
    model = models.get(new["$ref"].rsplit("/", 1)[-1], {})
    values = old.get("additionalProperties", True)
    return model.get("type") == "object" and (
        values is True
        or all(relevant(prop) == relevant(values) for prop in model.get("properties", {}).values())
    )


def differences(before, after):
    models = after["components"]["schemas"]
    if before["components"].get("securitySchemes") != after["components"].get("securitySchemes"):
        yield "Схемы авторизации"
    for path, methods in before["paths"].items():
        for method, operation in methods.items():
            endpoint = method.upper() + " " + path
            current = after["paths"].get(path, {}).get(method)
            if current is None:
                yield f"Удалён маршрут {endpoint}"
                continue
            for field in ("parameters", "security", "requestBody"):
                if relevant(operation.get(field)) != relevant(current.get(field)):
                    yield f"{endpoint} · {field}"
            for code, response in operation["responses"].items():
                actual = current["responses"].get(code)
                if actual is None or not response_compatible(response, actual, models):
                    yield f"{endpoint} · ответ {code}"
    for name, old in before["components"]["schemas"].items():
        if name in {"HTTPValidationError", "ValidationError"} and "Problem" in models:
            continue
        new = models.get(name)
        if new is None:
            yield f"Удалена схема {name}"
            continue
        for key in old.keys() | new.keys():
            if key == "properties":
                for field, value in old.get(key, {}).items():
                    if relevant(value) != relevant(new.get(key, {}).get(field)):
                        yield f"{name}.{field}"
            elif key == "required":
                if set(new.get(key, [])) != set(old.get(key, [])):
                    yield f"{name} · обязательные поля"
            elif key not in {"description", "title", "example", "examples"} and relevant(
                old.get(key)
            ) != relevant(new.get(key)):
                yield f"{name} · {key}"


def review(document):
    refs = subprocess.check_output(["git", "log", "--format=%H", "--", FILE]).decode().splitlines()
    if BASE not in refs:
        raise ValueError("Для сверки нужна полная история начиная с первой версионной схемы")
    snapshots = refs[: refs.index(BASE) + 1]
    for ref in snapshots:
        previous = json.loads(subprocess.check_output(["git", "show", f"{ref}:{FILE}"]))
        problems = list(differences(previous, document))
        if problems:
            raise ValueError(f"Несовместимость с {ref}: " + ", ".join(problems))
    return len(snapshots)
