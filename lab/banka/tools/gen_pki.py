"""İç PKI: kök CA ve sunucu sertifikaları (openssl, EC P-256). Lab kurulurken üretilir; anahtarlar depoya girmez.

    python lab/banka/tools/gen_pki.py lab/banka        # runtime/pki/{ca,waf,dmz-web}.{crt,key}

waf:     internet bankacılığının genel adı (ibank.bankaa.com.tr) ve genel IP'si; TLS internetten burada sonlanır.
dmz-web: WAF'ın arka ucu (iç TLS, 8443); WAF ile web sunucusu arası da şifreli.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

B = Path(sys.argv[1])
it = yaml.safe_load((B / "intent.yaml").read_text())
out = B / "runtime" / "pki"
out.mkdir(parents=True, exist_ok=True)


def run(*args: str) -> None:
    subprocess.run(["openssl", *args], check=True, capture_output=True)


run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "825",
    "-subj", "/C=TR/O=Banka A/CN=Banka A Lab Kok CA", "-keyout", str(out / "ca.key"), "-out", str(out / "ca.crt"),
    "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
for host, spec in it["hosts"].items():
    tls = spec.get("tls")
    if not tls:
        continue
    names = ",".join([f"DNS:{n}" for n in tls["names"]] + [f"IP:{spec['address']}"])
    key, csr, crt = out / f"{host}.key", out / f"{host}.csr", out / f"{host}.crt"
    run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj",
        f"/C=TR/O=Banka A/CN={tls['names'][0]}", "-keyout", str(key), "-out", str(csr))
    with tempfile.NamedTemporaryFile("w", suffix=".ext", delete=False) as ext:
        ext.write(f"subjectAltName={names}\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature\n")
    run("x509", "-req", "-in", str(csr), "-CA", str(out / "ca.crt"), "-CAkey", str(out / "ca.key"),
        "-CAcreateserial", "-days", "397", "-out", str(crt), "-extfile", ext.name)
    csr.unlink()
    key.chmod(0o644)        # container içindeki nginx okur; dizin git dışında
for host, spec in it["hosts"].items():   # 802.1X makine sertifikası (EAP-TLS istemcisi)
    d1x = spec.get("dot1x")
    if not d1x:
        continue
    key, csr, crt = out / f"{host}-8021x.key", out / f"{host}-8021x.csr", out / f"{host}-8021x.crt"
    run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj",
        f"/C=TR/O=Banka A/CN={d1x['identity']}", "-keyout", str(key), "-out", str(csr))
    with tempfile.NamedTemporaryFile("w", suffix=".ext", delete=False) as ext:
        ext.write(f"subjectAltName=DNS:{d1x['identity']}\nextendedKeyUsage=clientAuth\n"
                  "keyUsage=critical,digitalSignature\n")
    run("x509", "-req", "-in", str(csr), "-CA", str(out / "ca.crt"), "-CAkey", str(out / "ca.key"),
        "-CAcreateserial", "-days", "397", "-out", str(crt), "-extfile", ext.name)
    csr.unlink()
    key.chmod(0o644)
print("PKI:", sorted(p.name for p in out.glob("*.crt")))
