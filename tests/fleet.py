import ipaddress
import json
import os
import secrets
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from common.files import private
from deploy.company.layout import create
from deploy.company.plan import NODES, OBSERVERS, Deployment
from tests.compose_check import configuration
from tests.deployment_fixture import catalog, fixture
from tests.images import ensure, images


def mount(source: Path, target: str, write: bool = False):
    return {
        "type": "bind",
        "source": str(source.resolve()),
        "target": target,
        "read_only": not write,
        "bind": {"create_host_path": False},
    }


def container(user: str, role: str):
    return {
        "build": {
            "context": str(Path.cwd()),
            "dockerfile": "deploy/Dockerfile",
            "target": "operator",
        },
        "user": user,
        "entrypoint": ["python", "-m", "fleet_probe", role],
        "command": [],
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "profiles": ["tools"],
        "volumes": [mount(Path("tests/fleet_probe.py"), "/opt/netdoctor/fleet_probe.py")],
    }


def postgres(base: Path, materials: Path):
    return {
        "image": images()["postgres"],
        "networks": {"default": {"aliases": ["db.example.org"]}},
        "entrypoint": [
            "sh",
            "-ec",
            'cp /password /tmp/db-pass && cp /db.key /tmp/db-key && cp /db.crt /tmp/db-cert && chmod 600 /tmp/db-* && chown postgres /tmp/db-* && exec docker-entrypoint.sh "$$@"',
            "start",
        ],
        "command": [
            "postgres",
            "-c",
            "ssl=on",
            "-c",
            "ssl_cert_file=/tmp/db-cert",
            "-c",
            "ssl_key_file=/tmp/db-key",
            "-c",
            "log_statement=none",
            "-c",
            "log_min_error_statement=panic",
        ],
        "environment": {
            "POSTGRES_PASSWORD_FILE": "/tmp/db-pass",
            "POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256",
        },
        "tmpfs": ["/tmp:mode=1777,nosuid,noexec"],
        "volumes": [
            "database:/var/lib/postgresql",
            mount(base / "password", "/password"),
            mount(materials / "db.key", "/db.key"),
            mount(materials / "db.crt", "/db.crt"),
        ],
        "healthcheck": {
            "test": ["CMD", "pg_isready", "-U", "postgres", "-h", "127.0.0.1"],
            "interval": "2s",
            "timeout": "2s",
            "retries": 30,
        },
    }


@contextmanager
def network(project):
    uid = subprocess.check_output(
        ["docker", "network", "create", "--internal", project], text=True
    ).strip()
    if not len(uid) == 64 or not all(c in "0123456789abcdef" for c in uid):
        raise ValueError("Нет подтверждения создания изолированной сети")
    try:
        info = json.loads(subprocess.check_output(["docker", "network", "inspect", uid]))[0]
        if not info["Internal"] or info["Name"] != project:
            raise RuntimeError("Нужна внутренняя сеть этого стенда")
        subnet = next(
            ipaddress.ip_network(entry["Subnet"])
            for entry in info["IPAM"]["Config"]
            if ":" not in entry["Subnet"]
        )
        if subnet.num_addresses < 64:
            raise ValueError("Малая подсеть стенда")
        yield subnet
    finally:
        subprocess.run(["docker", "network", "rm", uid], check=True, stdout=subprocess.DEVNULL)


def layout(base: Path, project, subnet, installer=None):
    uid, gid = os.getuid(), os.getgid()
    if not uid or not gid:
        raise ValueError("Стенд запускается от непривилегированного пользователя")
    source, materials, root = fixture(base)
    env = json.loads(source.read_text())
    env.update(uid=uid, gid=gid, east=str(subnet[51]), west=str(subnet[52]))
    source.write_text(json.dumps(env))
    local = installer(base, env) if installer else None
    proof = base / "expected"
    proof.mkdir(mode=0o700)
    if not local:
        publication, trust = catalog(base, pair=True)
        create(source, materials, root, catalog=publication, trust=trust)
    plan = Deployment.load(source)
    user = f"{uid}:{gid}"
    for label in ("owner", "password"):
        private(base / label, secrets.token_urlsafe(36).encode())
    services = {
        "postgres": postgres(base, materials),
        "init": container(user, "initialize"),
        "inspect": container(user, "probe"),
    }
    if local:
        for actor in ("init", "inspect"):
            services[actor].pop("build")
            services[actor].update(
                image=local["operator"], pull_policy="never", platform=local["platform"]
            )
    services["init"]["volumes"] += [
        mount(root, "/kit", True),
        mount(proof, "/expected", True),
        mount(base / "owner", "/owner"),
        mount(base / "password", "/password"),
    ]
    authority = mount(materials / "db-ca.pem", "/trust")
    for item in ("init", "inspect"):
        services[item]["volumes"].append(authority)
    services["inspect"]["volumes"] += [
        mount(source, "/plan"),
        mount(proof, "/expected"),
        mount(root / "first-entry.json", "/invite"),
    ]
    if not local:
        services["inspect"]["volumes"] += [
            mount(publication, "/approved"),
            mount(trust, "/public-key"),
        ]
    if local:
        services["inspect"]["volumes"].append(mount(base / "servers.json", "/manifest"))
    secret_files = {}
    for node in NODES:
        flags = (
            ("-f", "compose.yaml", "-f", "compose.override.yaml", "-f", "compose.publish.yaml")
            if node == "cabinet" and not local
            else ()
        )
        config = configuration(root / node, *flags)
        for label, spec in config["services"].items():
            public = label == "edge"
            target = "edge" if public else "application" if node == "cabinet" else "point"
            if local:
                assert spec["image"] == local[target] and spec["pull_policy"] == "never"
                assert "build" not in spec
                spec["platform"] = local["platform"]
            identifier = node + "-edge" if public else "worker" if label == "worker" else node
            spec.pop("network_mode", None)
            spec.pop("networks", None)
            spec.pop("depends_on", None)
            spec["restart"] = "no"
            if "healthcheck" in spec:
                spec["healthcheck"].update(interval="2s", retries=25)
            for section in spec.get("secrets", []):
                ref = section["source"]
                source = node + "-" + ref
                secret_files[source] = {"file": config["secrets"][ref]["file"]}
                section.update(source=source, target=ref)
            if public:
                spec["network_mode"] = "service:" + node
                spec["depends_on"] = {node: {"condition": "service_healthy"}}
            else:
                if not local:
                    spec.pop("image")
                    spec["build"] = {
                        "context": str(Path.cwd()),
                        "dockerfile": "deploy/Dockerfile",
                        "target": target,
                    }
                if node in OBSERVERS:
                    spec["networks"] = {"default": {"ipv4_address": getattr(plan, node)}}
                    spec["command"] += ["--ca-file", "/trust"]
                    spec.setdefault("volumes", []).append(authority)
                elif label != "worker":
                    spec["networks"] = {"default": {"aliases": [plan.host(node)]}}
            services[identifier] = spec
    project = {
        "services": services,
        "secrets": secret_files,
        "networks": {"default": {"external": True, "name": project}},
        "volumes": {"database": {}},
    }
    file = base / "compose.json"
    private(file, json.dumps(project).encode())
    return file


def run(installer=None):
    for image in [images()["postgres"]] if installer else images().values():
        ensure(image)
    project = "netdoctor-staging-" + secrets.token_hex(7)
    with tempfile.TemporaryDirectory() as work, network(project) as subnet:
        file = layout(Path(work), project, subnet, installer)
        prefix = ["docker", "compose", "-p", project, "-f", file]

        def compose(*args, check=True):
            subprocess.run([*prefix, *args], check=check, timeout=420)

        try:
            if not installer:
                compose("--profile", "tools", "build", "--quiet")
            compose("up", "--no-build", "--wait", "-d", "postgres")
            compose("run", "--rm", "--no-deps", "init")
            compose("up", "--no-build", "--wait", "--wait-timeout", "120", "-d")
            compose("run", "--rm", "--no-deps", "inspect")
            compose("stop", "cabinet-edge")
            compose("restart", "cabinet", "worker")
            compose(
                "up", "--no-deps", "--no-build", "--force-recreate", "--wait", "-d", "cabinet-edge"
            )
            compose("run", "--rm", "--no-deps", "inspect")
            print("Пять частных площадок проверены в изолированной сети без публикации портов")
        except subprocess.CalledProcessError:
            compose("ps", "-a", check=False)
            raise
        finally:
            extra = [] if installer else ["--rmi", "local"]
            compose("--profile", "tools", "down", "--volumes", *extra)


if __name__ == "__main__":
    run()
