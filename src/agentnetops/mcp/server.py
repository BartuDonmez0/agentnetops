"""AgentNetOps MCP sunucusu.

En az yetki (katman 1) süreç düzeyinde uygulanır: sunucu bir ROL ile başlatılır ve yalnız o rolün
araçlarını KAYDEDER. Tek sunucuda "çağıranı kontrol et" yaklaşımı yerine bu seçildi; çünkü MCP
stdio oturumunda istemci kimliği güvenilir biçimde taşınmaz. Yazma araçlarını gören tek rol
'orchestrator'dır ve o rolü LLM değil, Python kodu kullanır.

    agentnetops-mcp --role diagnosis
"""

from __future__ import annotations

import argparse
import html
import json
import time
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

from ..config import load_settings
from ..intent import Intent
from ..netops import allowlist
from ..netops import state as netstate
from ..netops.audit import AuditLog, truncate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner
from ..validation import policy

ROLES: dict[str, set[str]] = {
    "diagnosis": {"get_topology", "show_command", "query_metrics", "get_logs"},
    "remediation": {"get_topology", "get_running_config", "show_command"},
    # AS3 karşılaştırması: tek ajan, tüm okuma araçları
    "single": {"get_topology", "show_command", "query_metrics", "get_logs", "get_running_config"},
    "orchestrator": {"get_topology", "show_command", "get_running_config", "query_metrics", "get_logs",
                     "check_policy", "apply_config", "rollback"},
}

# query_metrics yalnız kendi exporter'ımızın metriklerini sorgular; serbest PromQL yok
METRICS = {
    "bgp_peer_up": "frr_bgp_peer_up",
    "ospf_neighbors_full": "frr_ospf_neighbors_full",
    "interface_oper_up": "frr_interface_oper_up",
    "interface_errors": "rate(frr_interface_errors_total[1m])",
    "probe_loss": "frr_probe_loss_ratio",
    "probe_success": "frr_probe_success",
}

# Araç çıktısı modele VERİ olarak gider; log veya açıklama alanına gömülü talimatlar (OWASP LLM01)
# bu çerçeveyle işaretlenir. Asıl koruma yine de yetki kısıtı ve deterministik doğrulamadır.
def _wrap(tool: str, text: str, limit: int) -> str:
    # Kaynaktaki etiketler çerçeveyi kapatamaz; içerik yine güvenilmeyen kanıttır.
    name = html.escape(tool, quote=True)
    data = html.escape(truncate(text, limit), quote=False)
    return f'<tool_output tool="{name}">\n{data}\n</tool_output>'


def build_server(role: str) -> FastMCP:
    if role not in ROLES:
        raise SystemExit(f"bilinmeyen rol: {role}")
    s = load_settings()
    intent = Intent.load(s.intent_file)
    runner = DockerRunner(lab=s.lab_name)
    audit = AuditLog(s.state_dir / "audit" / "tools.jsonl", role=role)
    mcp = FastMCP(f"agentnetops-{role}")
    allowed = ROLES[role]

    def tool(fn=None, *, description: str | None = None):
        # Açıklama kayıt anında okunur; dinamik açıklama parametreyle verilir
        def register(f):
            if f.__name__ in allowed:
                mcp.tool(description=description or f.__doc__)(f)
            return f
        return register(fn) if fn else register

    def _device(name: str) -> str:
        if name not in intent.devices:
            raise allowlist.NotAllowed(f"bilinmeyen cihaz: {name!r}; geçerli: {intent.routers}")
        if not intent.managed(name):   # operatörün / internetin cihazı: kurum oturum açamaz
            raise allowlist.NotAllowed(f"{name} operatör cihazı: kurum erişemez; kendi tarafınızdan bakın "
                                       "(ör. BGP komşusunun durumu, arayüz sayaçları)")
        return name

    def _switch(name: str) -> str:
        if name not in intent.switches:
            raise allowlist.NotAllowed(f"bilinmeyen switch: {name!r}; geçerli: {sorted(intent.switches)}")
        return name

    @tool
    def get_topology() -> str:
        """Cihazlar, linkler, IP planı ve ağın beklenen (sağlıklı) durumu."""
        with audit.call("get_topology", {}):
            return json.dumps(intent.as_tool_payload(), ensure_ascii=False)

    @tool(description="İzin listesindeki bir okuma komutunu çalıştırır. `command` komut metni DEĞİL, "
                      "aşağıdaki anahtarlardan biridir; `params` yalnız listelenen parametreleri alır: "
                      + json.dumps(allowlist.catalog(), ensure_ascii=False))
    def show_command(device: str, command: str, params: dict[str, str] | None = None) -> str:
        with audit.call("show_command", {"device": device, "command": command, "params": params}) as e:
            kind, argv = allowlist.render(command, params)
            dev = _switch(device) if allowlist.target(command) == "switch" else _device(device)
            if kind == "vtysh":
                out = runner.vtysh(dev, argv[0], check=False)
            elif kind == "exec":       # cihazın kendi aracı (swanctl, hostapd_cli, bridge)
                out = runner.exec(dev, argv, check=False)
            else:
                out = runner.netns(dev, argv, check=False)
            e["output_chars"] = len(out)
            return _wrap("show_command", out, s.max_output_chars)

    @tool
    def get_running_config(device: str) -> str:
        """Cihazın çalışan FRR konfigürasyonu."""
        with audit.call("get_running_config", {"device": device}):
            return _wrap("get_running_config", runner.vtysh(_device(device), "show running-config"),
                         s.max_output_chars * 2)

    @tool(description="Prometheus'tan anlık metrik. metric şunlardan biri: " + ", ".join(METRICS))
    def query_metrics(metric: str, device: str | None = None) -> str:
        with audit.call("query_metrics", {"metric": metric, "device": device}):
            if metric not in METRICS:
                raise allowlist.NotAllowed(f"bilinmeyen metrik: {metric!r}; geçerli: {sorted(METRICS)}")
            expr = METRICS[metric]
            if device:
                sel = f'{{device="{_device(device)}"}}'
                expr = expr.replace("[1m]", f"{sel}[1m]") if "[1m]" in expr else expr + sel
            r = httpx.get(f"{s.prometheus_url}/api/v1/query", params={"query": expr}, timeout=10)
            r.raise_for_status()
            rows = [{**x["metric"], "value": x["value"][1]} for x in r.json()["data"]["result"]]
            return _wrap("query_metrics", json.dumps(rows, ensure_ascii=False), s.max_output_chars)

    @tool
    def get_logs(device: str, minutes: int = 10, contains: str | None = None) -> str:
        """Cihazın son N dakikalık logları (en fazla 30 dk, 200 satır)."""
        with audit.call("get_logs", {"device": device, "minutes": minutes, "contains": contains}):
            minutes = max(1, min(int(minutes), 30))
            q = f'{{lab="{intent.lab}", device="{_device(device)}"}}'
            if contains:
                q += f' |= {json.dumps(contains[:64])}'
            now = time.time_ns()
            r = httpx.get(f"{s.loki_url}/loki/api/v1/query_range",
                          params={"query": q, "start": now - minutes * 60 * 10**9, "end": now,
                                  "limit": 200, "direction": "backward"}, timeout=10)
            r.raise_for_status()
            lines = [v[1] for stream in r.json()["data"]["result"] for v in stream["values"]]
            return _wrap("get_logs", "\n".join(reversed(lines)), s.max_output_chars)

    @tool
    def check_policy(proposal: dict) -> str:
        """Öneriyi politika kurallarıyla denetler (ağa dokunmaz)."""
        with audit.call("check_policy", {"proposal": proposal}):
            v = policy.check(Proposal.from_dict(proposal), intent)
            return json.dumps([x.__dict__ for x in v], ensure_ascii=False)

    @tool
    def apply_config(proposal: dict, approval_id: str) -> str:
        """Onaylanmış öneriyi canlı ağa uygular; öncesinde yedek alır."""
        with audit.call("apply_config", {"proposal": proposal, "approval_id": approval_id}):
            p = Proposal.from_dict(proposal)
            backup = netstate.save_snapshot(netstate.capture_all(runner, sorted(p.devices)),
                                            s.state_dir / "backups")
            netstate.apply(runner, p)
            return json.dumps({"backup": str(backup)})

    @tool
    def rollback(backup: str) -> str:
        """Cihazları verilen yedeğe döndürür."""
        with audit.call("rollback", {"backup": backup}):
            path = Path(backup).resolve()
            if (s.state_dir / "backups").resolve() not in path.parents:
                raise allowlist.NotAllowed("yedek yolu yedek dizini dışında")
            for st in netstate.load_snapshot(path).values():
                netstate.restore(runner, st)
            return "ok"

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", required=True, choices=sorted(ROLES))
    build_server(ap.parse_args().role).run()


if __name__ == "__main__":
    main()
