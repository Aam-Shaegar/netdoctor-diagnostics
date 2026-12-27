import json
import os
import subprocess
import tempfile
from pathlib import Path

from deploy.company.layout import create
from deploy.company.plan import NODES
from tests.deployment_fixture import catalog, fixture


def render(root, *layouts):
    tag = "@sha256:" + "0" * 64
    env = {
        **os.environ,
        "ND_ENV": "staging",
        "ND_UID": "10001",
        "ND_GID": "10001",
        "ND_LAB": root,
        "ND_APP_IMAGE": "invalid.example/application" + tag,
        "ND_POINT_IMAGE": "invalid.example/point" + tag,
        "ND_HOST": "diagnostics.example.org",
        "ND_WEB_POINT": "https://alpha.example.org",
        "ND_SECRETS": root,
        "ND_INSTALL_ORIGIN": "https://diagnostics.example.org",
        "ND_OBSERVERS": "127.0.0.1",
        "ND_SITE": "fixture",
        "ND_ALPHA": "https://alpha.example.org",
        "ND_BETA": "https://beta.example.org",
        "ND_PUBLICATION_DIR": root,
        "ND_PUBLICATION_KEY": "0" * 64,
    }
    flags = [value for group in layouts for value in ("-f", f"deploy/compose.{group}.yaml")]
    data = subprocess.check_output(
        ["docker", "compose", "-p", "netdoctor-contract", *flags, "config", "--format", "json"],
        env=env,
    )
    return json.loads(data)["services"]


def grants(services, name):
    return {entry["source"] for entry in services[name]["secrets"]}


def configuration(home, *flags):
    output = subprocess.check_output(
        ["docker", "compose", *flags, "config", "--format", "json"],
        cwd=home,
        env={k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "ND_"))},
    )
    return json.loads(output)


def prepared(directory):
    source, materials, base = fixture(directory)
    installers, trust = catalog(directory)
    create(source, materials, base, catalog=installers, trust=trust)
    for node in NODES:
        home = base / node
        result = configuration(home)
        assert result["name"] == "netdoctor-staging-" + node
        for secret in result["secrets"].values():
            assert Path(secret["file"]).resolve().parent == (home / "secrets").resolve()
        for service in result["services"].values():
            assert service["read_only"]
            assert service["user"] == "10001:10001"
            assert "@sha256:" in service["image"]
        if node == "cabinet":
            assert "company-site" in grants(result["services"], "cabinet")
            installed = configuration(
                home,
                "-f",
                "compose.yaml",
                "-f",
                "compose.override.yaml",
                "-f",
                "compose.publish.yaml",
            )
            assert (
                installed["services"]["cabinet"]["environment"]["ND_PUBLICATION_KEY"]
                == trust.read_text()
            )
        elif node in {"east", "west"}:
            assert set(result["secrets"]) == {"witness"}
        else:
            assert (
                result["services"]["edge"]["environment"]["ND_OBSERVERS"]
                == "2001:db8::1 2001:db8::2"
            )


def main():
    with tempfile.TemporaryDirectory() as root:
        prepared(Path(root) / "generated")
        lab = render(root, "lab")
        assert not lab["postgres"].get("ports")
        local_site = json.loads(lab["cabinet"]["environment"]["ND_LAB_SITE"])
        assert local_site["alpha"] == lab["cabinet"]["environment"]["ND_WEB_POINT"]
        for name in ("cabinet", "alpha", "beta"):
            assert lab[name]["ports"][0]["host_ip"] == "127.0.0.1"
            assert len(lab[name]["networks"]) == 2
        assert grants(lab, "delivery") == {"nd_delivery"}
        assert "owner" not in grants(lab, "cabinet")
        assert grants(lab, "east").isdisjoint(grants(lab, "west"))
        for layouts in (
            ("service",),
            ("service", "publish"),
            ("service", "company"),
            ("service", "company", "publish"),
            ("point",),
            ("observer",),
        ):
            services = render(root, *layouts)
            for service in services.values():
                assert "@sha256:" in service["image"]
                assert service["read_only"]
                assert not service.get("privileged") and "ALL" in service["cap_drop"]
                assert service["user"] == "10001:10001"
            if "cabinet" in services:
                assert grants(services, "worker") == {"worker-db", "ca", "partners"}
                assert "worker-db" not in grants(services, "cabinet")
                assert grants(services, "edge") == {"tls-cert", "tls-key"}
                assert ("company-site" in grants(services, "cabinet")) == ("company" in layouts)
                assert "company-site" not in grants(services, "worker")
                assert ("ND_PUBLICATION_DIR" in services["cabinet"]["environment"]) == (
                    "publish" in layouts
                )
    print("Compose OK · изоляция БД и наблюдателей, рабочие роли, точки, TLS, каталог")


if __name__ == "__main__":
    main()
