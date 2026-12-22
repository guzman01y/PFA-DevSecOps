"""PFA local. Default: read only. --watch checks every 120s until Ctrl+C."""

import base64
import hashlib
import json
import os
import re
import subprocess as sp
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = "guzman01y/PFA-DevSecOps"
WF = ".github/workflows/devsecops.yml"
PIN = "0ce11b968213e2a5e55a74e12083b2ba68e14f6d2da951cf471fb3beb52356a2"
COMPOSE = 'services:\r\n  web:\r\n    image: ${APP_IMAGE:?Image required}\r\n    ports:\r\n      - "127.0.0.1:${APP_PORT:-8080}:8000"\r\n    environment:\r\n      DATABASE_PATH: /app/data/tasks.db\r\n    read_only: true\r\n    cap_drop:\r\n      - ALL\r\n    security_opt:\r\n      - no-new-privileges:true\r\n    tmpfs:\r\n      - /tmp\r\n    volumes:\r\n      - app_data:/app/data\r\n\r\nvolumes:\r\n  app_data:\r\n'
NAME = "pfa-production-web-1"
import shutil
import traceback

TOOLS = {}


def locate(name):
    custom = os.getenv("PFA_" + name.upper() + "_EXE")
    candidates = (
        [custom] if custom else [shutil.which(name), shutil.which(name + ".exe")]
    )
    if not custom and os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet"
        pf = Path(os.environ["ProgramFiles"])
        candidates.extend(
            [
                root / "Links" / (name + ".exe"),
                pf / "GitHub CLI" / (name + ".exe"),
                pf / "Docker" / "Docker" / "resources" / "bin" / (name + ".exe"),
            ]
        )
        if name == "cosign":
            for d in (root / "Packages", pf / "WinGet" / "Packages"):
                for x in ("cosign.exe", "cosign-windows-amd64.exe"):
                    candidates.extend(d.glob("Sigstore.Cosign_*/**/" + x))
    for c in candidates:
        if c and Path(c).is_absolute() and Path(c).is_file():
            return str(Path(c).resolve())
    raise FileNotFoundError(
        "Programme introuvable: " + name + " ; verifier Get-Command " + name + " -All"
    )


def cmd(*a, env=None):
    name = a[0]
    if name not in TOOLS:
        TOOLS[name] = locate(name)
        print(name, "->", TOOLS[name], flush=True)
    try:
        return sp.check_output(
            [TOOLS[name], *a[1:]], encoding="utf8", env=env, timeout=240
        ).strip()
    except OSError as e:
        raise RuntimeError(f"Impossible de lancer {name} ({TOOLS[name]}): {e}") from e


def api(path):
    return json.loads(cmd("gh", "api", "repos/" + REPO + "/" + path))


def require(b, msg):
    if not b:
        raise RuntimeError(msg)


def valid(ref):
    return re.fullmatch(r"guzman57/pfa-devsecops@sha256:[0-9a-f]{64}", ref)


def head():
    return api("commits/main")["sha"]


def gate(run, sha, jobs):
    require(
        run["head_sha"] == sha
        and run["event"] == "push"
        and run["head_branch"] == "main"
        and run["status"] == "completed"
        and run["conclusion"] == "success",
        "main en attente ou en echec",
    )
    expected = {
        "Build, Lint and Tests",
        "Source Code Security",
        "Container and Infrastructure Security",
        "Publish and Sign Image",
        "Staging Deployment and DAST",
    }
    require(
        expected <= {j["name"] for j in jobs if j["conclusion"] == "success"},
        "Jobs incomplets",
    )
    require(
        any(
            j["name"] == "Staging Deployment and DAST"
            and any(
                x["name"] == "DAST Quality Gate" and x["conclusion"] == "success"
                for x in j["steps"]
            )
            for j in jobs
        ),
        "DAST non valide",
    )


def inspect():
    return json.loads(cmd("docker", "inspect", NAME))[0]


def healthy(ref):
    i = inspect()
    require(
        i["Config"]["Image"] == ref and i["State"]["Health"]["Status"] == "healthy",
        "Image ou sante incorrecte",
    )
    with urllib.request.urlopen("http://127.0.0.1:8082/health", timeout=8) as r:
        require(json.load(r)["status"] == "ok", "health invalide")


def cycle(apply):
    sha = head()
    run = api("actions/workflows/devsecops.yml/runs?branch=main&event=push&per_page=1")[
        "workflow_runs"
    ][0]
    rid = str(run["id"])
    print("Run", rid, run["conclusion"], flush=True)
    gate(run, sha, api("actions/runs/" + rid + "/jobs?per_page=100")["jobs"])
    raw = base64.b64decode(api("contents/" + WF + "?ref=" + sha)["content"])
    require(
        hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == PIN,
        "Workflow modifie - revue requise",
    )
    with tempfile.TemporaryDirectory() as tmp:
        cmd(
            "gh",
            "run",
            "download",
            rid,
            "-R",
            REPO,
            "-n",
            "signature-evidence",
            "-D",
            tmp,
        )
        files = list(Path(tmp).rglob("image-ref.txt"))
        require(
            len(files) == 1, "image-ref.txt absent ou ambigu dans signature-evidence"
        )
        f = files[0]
        target = f.read_text().strip()
        require(valid(target), "Reference invalide")
        args = [
            "cosign",
            "verify",
            "--certificate-identity",
            "https://github.com/" + REPO + "/" + WF + "@refs/heads/main",
            "--certificate-oidc-issuer",
            "https://token.actions.githubusercontent.com",
        ]
        try:
            cmd(*args, target)
        except sp.CalledProcessError:
            cmd(*args, "--new-bundle-format=false", target)
        i = inspect()
        old = i["Config"]["Image"]
        require(
            valid(old)
            and any(
                m.get("Name") == "pfa-production_app_data"
                and m["Destination"] == "/app/data"
                for m in i["Mounts"]
            ),
            "Verifier projet et volume",
        )
        print("Signature OK", target)
        if old == target:
            healthy(target)
            print("Deja a jour et healthy", flush=True)
            return
        if not apply:
            print("Simulation. Aucun deploiement.")
            return
        compose = Path(tmp) / "local.yml"
        compose.write_text(COMPOSE, encoding="utf8")

        def start(ref):
            cmd(
                "docker",
                "compose",
                "-p",
                "pfa-production",
                "-f",
                str(compose),
                "up",
                "-d",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "120",
                "web",
                env=dict(os.environ, APP_PORT="8082", APP_IMAGE=ref),
            )
            healthy(ref)

        cmd("docker", "image", "inspect", old)
        cmd("docker", "pull", target)
        require(head() == sha and inspect()["Config"]["Image"] == old, "Etat modifie")
        try:
            start(target)
        except Exception:
            print("Echec, tentative de restauration")
            start(old)
            raise
        print("Production mise a jour", flush=True)


if __name__ == "__main__":
    watch = sys.argv[1:] == ["--watch"]
    if sys.argv[1:] and not watch:
        sys.exit("Option possible: --watch")
    while True:
        try:
            cycle(watch)
        except (OSError, RuntimeError, sp.SubprocessError, ValueError) as e:
            print("Aucun succes confirme:", e, flush=True)
            if not watch:
                traceback.print_exc()
                sys.exit(1)
        if not watch:
            break
        time.sleep(120)
