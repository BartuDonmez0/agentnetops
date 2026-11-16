"""AAA gizli bilgileri: RADIUS paylaşılan anahtarı, istemci ağları, kullanıcı parolaları, acil durum hesabı.

    python lab/banka/tools/gen_aaa.py lab/banka      # runtime/secrets/ (git dışı), lab kurulurken

radius.secret   cihazların ve AAA sunucusunun paylaşılan anahtarı
aaa-clients     FreeRADIUS clients.conf (intent aaa.nas_clients)
aaa-users       FreeRADIUS kullanıcıları (rastgele parolalar)
<kullanıcı>.pass  jump'taki PAM kasası (parola yalnız orada, düz metin değil kullanıcıya gösterilmez)
acil.hash       cihazlardaki yerel acil durum hesabının SHA-512 crypt özeti; acil.pass kasada
"""

import secrets
import subprocess
import sys
from pathlib import Path

import yaml

B = Path(sys.argv[1])
it = yaml.safe_load((B / "intent.yaml").read_text())
aaa = it["aaa"]
out = B / "runtime" / "secrets"
out.mkdir(parents=True, exist_ok=True)


def put(name: str, text: str) -> None:
    f = out / name
    f.write_text(text)
    f.chmod(0o644)     # container içindeki radiusd / sshd okur; dizin git dışında


secret = secrets.token_urlsafe(24)
put("radius.secret", secret + "\n")
put("aaa-clients", "# lab kurulurken üretildi; depoya girmez\n" + "".join(
    f"client {name} {{\n\tipaddr = {net}\n\tsecret = {secret}\n\tshortname = {name}\n"
    "\trequire_message_authenticator = yes\n}\n" for name, net in aaa["nas_clients"].items()))
users = []
for u in aaa["users"]:
    pw = secrets.token_urlsafe(18)
    put(f"{u}.pass", pw)
    users.append(f'{u}\tCleartext-Password := "{pw}"\n\tService-Type = Administrative-User,\n'
                 '\tReply-Message = "Banka A ag operasyonu: oturum kaydediliyor"\n')
put("aaa-users", "# lab kurulurken üretildi; depoya girmez\n" + "\n".join(users))
pw = secrets.token_urlsafe(18)
put(f"{aaa['break_glass']}.pass", pw)
h = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=pw, capture_output=True, text=True, check=True)
put(f"{aaa['break_glass']}.hash", h.stdout.strip() + "\n")
srv = it["oob"]["servers"][aaa["server"]]["address"]
for sw, spec in it["switches"].items():   # 802.1X kimlik doğrulayıcı (hostapd, wired): port başına bir örnek
    for port in spec.get("dot1x", []):
        put(f"{sw}-{port}.hostapd.conf", f"""# {sw} {port}: kablolu 802.1X kimlik doğrulayıcı (lab kurulurken üretildi)
interface={port}
driver=wired
logger_syslog=-1
logger_syslog_level=2
logger_stdout=-1
logger_stdout_level=2
ctrl_interface=/var/run/hostapd
ieee8021x=1
eapol_version=2
use_pae_group_addr=1
eap_reauth_period=3600
nas_identifier={sw}
own_ip_addr={it['oob']['members'][sw]}
auth_server_addr={srv}
auth_server_port=1812
auth_server_shared_secret={secret}
acct_server_addr={srv}
acct_server_port=1813
acct_server_shared_secret={secret}
radius_acct_interim_interval=600
""")
print("AAA:", len(aaa["users"]), "kullanıcı,", len(aaa["nas_clients"]), "istemci ağı")
