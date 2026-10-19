# Kurulum ve günlük çalışma

## 1. Sunucu (bir kez, fiziksel başında veya mevcut SSH ile)

```sh
git clone git@github.com:BartuDonmez0/agentnetops.git /tmp/agentnetops
sudo TEAM_USERS="bartu tunahan" /tmp/agentnetops/scripts/server-setup.sh
```

Script şunları yapar: Docker, Containerlab, uv, Tailscale (`--ssh`), `sch_netem` modülü, kullanıcılar
(`docker`, `clab_admins`, `agentnetops` grupları), ortak dizin `/srv/agentnetops`, uyku modunu kapatma.
Sonunda elle yapılacakları listeler (BIOS'ta elektrik gelince açılma, Tailscale key expiry, `.env`).

Her geliştiricinin Mac'ten `ssh-copy-id` ile anahtarı eklemesinden sonra:

```sh
sudo TEAM_USERS="bartu tunahan" HARDEN_SSH=1 ENABLE_UFW=1 /tmp/agentnetops/scripts/server-setup.sh
```

## 2. Mac'ten bağlanma

1. Tailscale uygulamasını kur, aynı tailnet'e gir (ikinci kişi davet edilir).
2. `~/.ssh/config`:
   ```
   Host agentnetops
     HostName agentnetops        # MagicDNS adı
     User bartu
   ```
3. VS Code → Remote-SSH → `agentnetops`. Kod sunucuda, her kişinin kendi kopyasında: `~/agentnetops`.
4. Grafana: `https://agentnetops.<tailnet>.ts.net` (sunucuda bir kez `sudo tailscale serve --bg --https=443 http://127.0.0.1:3000`).

## 3. Proje ortamı (her geliştirici, sunucuda)

```sh
git clone git@github.com:BartuDonmez0/agentnetops.git ~/agentnetops && cd ~/agentnetops
uv venv && uv pip install -e ".[dev]"
make test
```

## 4. Ağı ve izlemeyi başlatma

```sh
make lab-up            # ortak kilitle; yakınsamayı bekler
make mon-up            # Prometheus, Alertmanager, Loki, Alloy, Grafana
make exporter          # tmux içinde bırak
make listen            # webhook alıcısı, tmux içinde bırak
agentnetops check      # tüm intent testleri ✓ olmalı
```

## 5. Bir arıza döngüsü

```sh
agentnetops-fault list
agentnetops-fault inject S1-interface-down
agentnetops watch      # alarm gelince teşhis → öneri → doğrulama → onay ekranı
make lab-reset         # bir sonraki deneyden önce temiz ağ
```

## Sorun giderme

- `permission denied` (docker/containerlab): grup üyeliği için oturumu kapatıp aç.
- FRR container'ı `:ro` bind yüzünden açılmıyorsa: `docs/tasarim-notlari.md` §3 ilk madde.
- Lab kilidi: `cat /srv/agentnetops/state/lab.lock` kimin tuttuğunu gösterir.
