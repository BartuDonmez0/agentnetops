"""Container içinde komut çalıştırma. Kabuk (shell) hiç kullanılmaz: argv listesi doğrudan verilir,
böylece parametre içine gömülü '; rm -rf' gibi ekler komut olarak yorumlanmaz."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

# FRR imajında tc ve JSON destekli iproute2 olmayabilir; kernel işlemleri cihazın ağ ad alanına
# bağlanan bu araç container'ında yapılır (host'ta root gerekmez, docker grubu yeterli).
NETSHOOT_IMAGE = "nicolaka/netshoot:v0.13"


class RunnerError(RuntimeError):
    pass


@dataclass
class DockerRunner:
    lab: str
    timeout_s: int = 20

    def container(self, node: str) -> str:
        return f"clab-{self.lab}-{node}"

    def _run(self, cmd: list[str], node: str, check: bool, stdin: str | None = None,
             extra_timeout: int = 0, *, timeout_s: float | None = None) -> str:
        try:
            proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True,
                                  timeout=timeout_s if timeout_s is not None else self.timeout_s + extra_timeout)
        except subprocess.TimeoutExpired as exc:
            raise RunnerError(f"{node}: zaman aşımı: {cmd[-3:]}") from exc
        if check and proc.returncode != 0:
            raise RunnerError(f"{node}: {cmd[-3:]} → kod {proc.returncode}: {proc.stderr.strip()[:500]}")
        return proc.stdout

    def exec(self, node: str, argv: list[str], check: bool = True, *, timeout_s: float | None = None) -> str:
        return self._run(["docker", "exec", self.container(node), *argv], node, check, timeout_s=timeout_s)

    def exec_rc(self, node: str, argv: list[str]) -> tuple[int, str, str]:
        """(çıkış kodu, stdout, stderr): hata yorumunu çağırana bırakır."""
        cmd = ["docker", "exec", self.container(node), *argv]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s * 3)
        except subprocess.TimeoutExpired as exc:
            raise RunnerError(f"{node}: zaman aşımı: {argv[:3]}") from exc
        return proc.returncode, proc.stdout, proc.stderr

    def exec_stdin(self, node: str, argv: list[str], data: str) -> str:
        return self._run(["docker", "exec", "-i", self.container(node), *argv], node, True, stdin=data)

    def netns(self, node: str, argv: list[str], check: bool = True, *, timeout_s: float | None = None) -> str:
        cmd = ["docker", "run", "--rm", "--network", f"container:{self.container(node)}",
               "--cap-add", "NET_ADMIN", NETSHOOT_IMAGE, *argv]
        return self._run(cmd, node, check, extra_timeout=20, timeout_s=timeout_s)

    def vtysh(self, node: str, *commands: str, check: bool = True,
              timeout_s: float | None = None) -> str:
        argv = ["vtysh"]
        for c in commands:
            argv += ["-c", c]
        return self.exec(node, argv, check=check, timeout_s=timeout_s)
