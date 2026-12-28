"""Check the standalone release offline. Registry verification is explicit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

if __package__:
    from . import package
else:
    import package  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[1]
HASH = re.compile(r"sha256:[0-9a-f]{64}")
PIN = re.compile(r"([\w.-]+(?:\[[\w,-]+\])?)(==[^\s*]+| @ https://[^\s]+)")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def pin(text):
    match = PIN.fullmatch(text)
    if not match:
        raise ValueError(f"Expected an exact requirement for {text.split()[0]}")
    return re.sub(r"[-_.]+", "-", match[1]).lower(), match[2]


def requirements(path):
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line.startswith("-r "):
            yield from requirements(path.parent / line[3:])
        elif line and not line.startswith("#"):
            yield pin(line)


def dependencies():
    versions: dict[str, str] = {}
    for stem in ("requirements-build", "requirements", "requirements-dev"):
        locked = {}
        for line in (ROOT / f"{stem}.lock").read_text().replace("\\\n", "").splitlines():
            requirement, *hashes = line.split("--hash=")
            name, value = pin(requirement.strip())
            check(hashes and all(HASH.fullmatch(h.strip()) for h in hashes), f"Missing hash for {name}")
            check(name not in locked and versions.setdefault(name, value) == value, f"Conflicting {name}")
            locked[name] = value
        if stem != "requirements-build":
            for name, value in requirements(ROOT / f"{stem}.txt"):
                check(locked.get(name) == value, f"{name} differs from the reviewed lock")
        print(f"{stem}: {len(locked)} hashed versions")
    for project in ("frontend", "admin", "deploy/sdk-tests"):
        path = ROOT / project
        manifest = json.loads((path / "package.json").read_text())
        lock = json.loads((path / "package-lock.json").read_text())["packages"]
        groups = ("devDependencies",) if project == "deploy/sdk-tests" else ("dependencies", "devDependencies")
        for group in groups:
            check(manifest[group] == lock[""][group], f"Stale {project} lock")
        for name, item in lock.items():
            if name.startswith("node_modules/"):
                if item.get("link"):
                    check(item["resolved"] == "../packages/frontend-sdk", f"Unexpected link in {name}")
                else:
                    check(item.get("integrity") and item["resolved"].startswith("https://"), f"Unpinned {name}")
        print(f"{project}: {len(lock)} npm lock entries")
    for group in ("pre", "team"):
        catalog = ROOT / "deploy/sdk-tests/materials" / group / "catalog.json"
        content = json.loads(catalog.read_text())
        check(set(content) == {"items"} and content["items"], "Missing public test catalog")
        for item in content["items"]:
            check("title" in item and set(item) <= {"title", "description", "category"}
                  and all(isinstance(v, str) and "://" not in v for v in item.values()),
                  f"Unexpected data in {catalog.name}")


def verify_index(name, record):
    # Only Docker Official Images, public pull scope, no Docker config or stored credentials.
    repo = name.split(":")[0]
    check(re.fullmatch("[a-z0-9]+", repo), "Invalid repository")
    url = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/" + repo + ":pull"
    with urllib.request.urlopen(url, timeout=20) as response:
        token = json.load(response)["token"]
    digest = record["digest"]
    request = urllib.request.Request(f"https://registry-1.docker.io/v2/library/{repo}/manifests/{digest}", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json",
    })
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read()
        check(digest == response.headers["Docker-Content-Digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(),
              f"Digest mismatch for {name}")
    for arch, value in record["platforms"].items():
        check(any(entry["platform"]["architecture"] == arch and entry["platform"]["os"] == "linux"
                  and entry["digest"] == value for entry in json.loads(raw)["manifests"]), f"Invalid {name}/{arch}")


def images(remote=False):
    records = json.loads((ROOT / "deploy/images.lock.json").read_text())
    expected = set()
    for name, record in records.items():
        check(HASH.fullmatch(record["digest"]) and set(record["platforms"]) == {"amd64", "arm64"}
              and all(HASH.fullmatch(d) for d in record["platforms"].values()), f"Invalid image record for {name}")
        expected.add(name + "@" + record["digest"])
        if remote:
            verify_index(name, record)
            print(f"{name} verified against registry")
    found = set(re.findall(r"^\s*image:\s*(\S+)", (ROOT / "compose.yaml").read_text(), re.M))
    for suffix in ("python", "web"):
        dockerfile = (ROOT / f"deploy/Dockerfile.{suffix}").read_text()
        stages = set()
        for ref, alias in re.findall(r"^FROM\s+(\S+)\s+AS\s+(\S+)", dockerfile, re.M | re.I):
            if ref not in stages:
                found.add(ref)
            stages.add(alias)
        check(len(stages) == len(re.findall(r"^FROM\s", dockerfile, re.M | re.I)), "Unreviewed build stage")
    check(found == expected, "Container references do not match deploy/images.lock.json")


def compose(directory):
    # Compose must never read the local .env or address the daemon.
    (directory / "compose.yaml").write_bytes((ROOT / "compose.yaml").read_bytes())
    env = {"PATH": os.environ["PATH"], "DATABASE_NAME": "offline", "DATABASE_USER": "offline",
           "DATABASE_PASSWORD": "offline", "HISPEED_CONTAINER_UID": "501"}
    config = subprocess.check_output(["docker", "compose", "--env-file", os.devnull, "-f", "compose.yaml",
                                      "config", "--format", "json"], cwd=directory, env=env)
    services = json.loads(config)["services"]
    check("8001/ready" in str(services["backend"]["healthcheck"]), "Missing readiness probe")
    for name, service in services.items():
        check(service.get("cap_drop") == ["ALL"] and "no-new-privileges:true" in service.get("security_opt", []),
              f"Unsafe capabilities for {name}")
        if name in ("postgres", "redis"):
            check(service.get("user") == name, f"Invalid {name} user")
        else:
            check(service.get("read_only") and service.get("tmpfs"), f"Writable root for {name}")
            if name not in ("frontend", "admin"):
                check(service["build"]["args"]["HISPEED_CONTAINER_UID"] == "501", "Unbound UID")
                check(all(v.get("read_only") for v in service["volumes"] if v["type"] == "bind"),
                      f"Writable bind mount for {name}")
        for port in service.get("ports", []):
            check(port.get("host_ip") == "127.0.0.1" and port["target"] == 8080, f"Exposed {name} port")
    print(f"Compose: {len(services)} services checked with synthetic settings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose", action="store_true", help="validate with the local Compose CLI")
    parser.add_argument("--registry", action="store_true", help="also verify digests against Docker Hub over HTTPS")
    args = parser.parse_args()
    dependencies()
    images(args.registry)
    with tempfile.TemporaryDirectory(prefix="hispeed-release-") as directory:
        path = Path(directory)
        if args.compose:
            compose(path)
        _, size, digest = package.build(ROOT, path)
        check(package.build(ROOT, path)[2] == digest, "Two consecutive source packages differ")
        print(f"Source package: {size} files, repeatable SHA256 {digest}")


if __name__ == "__main__":
    main()
