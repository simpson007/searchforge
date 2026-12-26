"""Run one immutable verifier with typed arguments. No user scripts or host mounts."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from .verify import SUITES

IMAGE = "searchforge-verifier:0.6.0"
MAC_PROFILE = (
    "(version 1)(allow default)(deny network*)(deny file-write*)(deny process-fork)"
)
WORKER = Path(__file__).with_name("verify.py").resolve()
TIMEOUT = 45


def engine_name(engine):
    if engine == "docker":
        return "Docker · 禁网 / 只读 / 1 CPU / 512 MiB"
    if sys.platform == "darwin":
        return "macOS 沙箱 · 禁网 / 禁写 / 禁派生进程"
    return "Python 子进程 · 非系统沙箱"


def arguments(spec):
    args = [spec["suite"], "--size", str(spec["size"]), "--metric", spec["metric"]]
    if spec["digits"]:
        args += ["--digits", str(spec["digits"]), "--control"]
    if spec["limit_ms"] is not None:
        args += ["--limit-ms", str(spec["limit_ms"])]
    if spec["strict"]:
        args += ["--strict"]
    return args


def docker_args(name):
    return [
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=32",
        "--cpus=1",
        "--memory=512m",
        "--memory-swap=512m",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
        IMAGE,
    ]


def execute_plan(spec, engine):
    if not spec:
        return None
    label = engine_name(engine)

    def blocked(message):
        return {"engine": label, "blocked": message, "rows": [], "suite": spec["suite"]}

    docker = engine == "docker"
    args = arguments(spec)
    env = None
    if docker:
        cli = shutil.which("docker")
        if not cli:
            return blocked(
                "未找到 Docker CLI。请安装并启动 Docker，或手动选择本机执行。"
            )
        name = "sf-" + uuid.uuid4().hex
        cmd = [cli, *docker_args(name), *args]
    else:
        cmd = [sys.executable, "-I", "-B", str(WORKER), *args]
        if sys.platform == "darwin":
            cmd = ["/usr/bin/sandbox-exec", "-p", MAC_PROFILE, *cmd]
        env = {
            k: os.environ[k]
            for k in ("SYSTEMROOT", "WINDIR", "LANG", "LC_ALL")
            if k in os.environ
        }
        env["PATH"] = os.defpath
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=TIMEOUT,
            env=env,
            check=False,
        )
        if proc.returncode:
            if docker and proc.returncode == 125:
                return blocked(
                    "Docker 服务或本地镜像不可用。请启动 Docker 并构建 "
                    + IMAGE
                    + "，未回退到宿主机。"
                )
            return blocked(f"验证进程退出（{proc.returncode}），没有可用的测量结果。")
        data = json.loads(proc.stdout)
        if (
            data["revision"] != 3
            or data["suite"] != spec["suite"]
            or any(
                data[k] != spec[k]
                for k in ("size", "metric", "strict", "limit_ms", "digits", "rounds")
            )
            or (spec["digits"] and not data.get("control"))
            or {r["repo"] for r in data["rows"]} != set(SUITES[spec["suite"]][2])
        ):
            return blocked("执行器返回的规格不一致，请更新验证镜像。")
        data["engine"] = label
        if docker:
            data["command"] = "docker " + " ".join([*docker_args("sf-replay"), *args])
        return data
    except subprocess.TimeoutExpired:
        if docker:
            try:
                cleanup = subprocess.run(
                    [cli, "rm", "-f", name], capture_output=True, timeout=5, check=False
                )
                if cleanup.returncode:
                    return blocked("验证超时，容器清理未确认：" + name)
            except (OSError, subprocess.TimeoutExpired):
                return blocked("验证超时，容器清理未确认：" + name)
        return blocked(f"验证超过 {TIMEOUT} 秒，已终止。请减小测试规模。")
    except (OSError, ValueError, KeyError, TypeError):
        return blocked("执行环境或返回格式异常，请检查验证器。")
