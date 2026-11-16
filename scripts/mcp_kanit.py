"""MCP güvenlik sınırının kanıtı (LLM gerekmez): gerçek MCP istemcisiyle her rolün sunucusuna bağlanır.

    .venv/bin/python scripts/mcp_kanit.py     → ekrana tablo + state/runs/mcp-kanit-<zaman>.json

Gösterilen: (1) rol başına görünen araçlar (teşhis ajanı yazma aracını hiç görmez), (2) izinli okuma
komutu çalışır, (3) izin listesi dışı komut / serbest metin reddedilir, (4) teşhis rolünden yazma
çağrısı denenirse araç yoktur, (5) her çağrı denetim kaydına düşer.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parents[1]
STATE = Path("/home/tasarimproje/state")
con = Console()


async def call(role: str, fn):
    params = StdioServerParameters(command=sys.executable, args=["-m", "agentnetops.mcp.server", "--role", role],
                                   env={**os.environ, "FASTMCP_LOG_LEVEL": "WARNING"})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        return await fn(s)


def text(res) -> str:
    return "\n".join(getattr(c, "text", "") for c in res.content)


async def main() -> None:
    out: dict = {"ts": time.time(), "roles": {}, "calls": []}
    t = Table(title="Rol başına MCP araçları")
    t.add_column("rol")
    t.add_column("araç sayısı")
    t.add_column("yazma aracı görünür mü?")
    t.add_column("araçlar")
    for role in ("diagnosis", "remediation", "single", "orchestrator"):
        names = await call(role, lambda s: s.list_tools())
        names = sorted(x.name for x in names.tools)
        out["roles"][role] = names
        writes = [n for n in names if n in ("apply_config", "rollback")]
        t.add_row(role, str(len(names)), "EVET: " + ", ".join(writes) if writes else "hayır", ", ".join(names))
    con.print(t)

    async def tries(s):
        rows = []
        cases = [
            ("izinli okuma", "show_command", {"device": "core1", "command": "ospf_neighbors"}),
            ("izin listesi dışı komut", "show_command", {"device": "core1", "command": "configure terminal"}),
            ("serbest metinle enjeksiyon", "show_command",
             {"device": "core1", "command": "interface_detail", "params": {"interface": "eth1; reboot"}}),
            ("yönetim dışı cihaz", "show_command", {"device": "host-sunucu", "command": "interfaces"}),
            ("teşhis rolünden yazma denemesi", "apply_config", {"proposal": {}, "approval_id": "x"}),
        ]
        for label, tool, args in cases:
            try:
                res = await s.call_tool(tool, args)
                body = text(res)
                ok = not res.isError and "HATA" not in body[:80] and "reddedildi" not in body[:120].lower()
            except Exception as exc:  # aracın hiç olmaması da burada görünür
                body, ok = f"istisna: {exc}", False
            rows.append({"durum": label, "tool": tool, "args": args, "kabul": ok, "yanit": body[:300]})
        return rows

    rows = await call("diagnosis", tries)
    out["calls"] = rows
    t2 = Table(title="Teşhis rolü (diagnosis) üzerinden denemeler")
    t2.add_column("deneme")
    t2.add_column("araç")
    t2.add_column("sonuç")
    t2.add_column("sunucunun yanıtı (ilk satır)")
    for r in rows:
        t2.add_row(r["durum"], r["tool"], "[green]çalıştı[/]" if r["kabul"] else "[red]reddedildi[/]",
                   r["yanit"].strip().splitlines()[0][:90] if r["yanit"].strip() else "")
    con.print(t2)

    audit = STATE / "audit" / "tools.jsonl"
    last = [json.loads(x) for x in audit.read_text().splitlines()[-len(rows):]] if audit.exists() else []
    out["audit_tail"] = last
    con.print(f"Denetim kaydı: {audit} (son {len(last)} çağrı yazıldı)")
    dst = STATE / "runs" / f"mcp-kanit-{int(time.time())}.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    con.print(f"Kanıt dosyası: {dst}")


if __name__ == "__main__":
    asyncio.run(main())
