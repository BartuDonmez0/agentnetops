.PHONY: test lint lab-up lab-down lab-reset lab-status mon-up mon-down exporter listen viewer dashboards doc services status

test:
	pytest -q

lint:
	ruff check src tests

lab-up:
	scripts/lab.sh up

lab-down:
	scripts/lab.sh down

lab-reset:
	scripts/lab.sh reset

lab-status:
	scripts/lab.sh status

mon-up:
	docker compose -f monitoring/compose.yaml up -d

mon-down:
	docker compose -f monitoring/compose.yaml down

# tmux içinde, düşerse yeniden başlar:  tmux new -d -s ano-exporter make exporter
exporter:
	while true; do .venv/bin/agentnetops-exporter; echo "exporter düştü, 5 sn sonra yeniden"; sleep 5; done

listen:
	while true; do .venv/bin/agentnetops listen; sleep 5; done

viewer:
	while true; do .venv/bin/agentnetops-viewer; sleep 5; done

dashboards:
	python3 monitoring/grafana/build_dashboards.py

# Proje dokümanı v3 + Tunahan devir rehberi (şekiller, Markdown, PDF; sayılar deney verisinden)
doc:
	.venv/bin/python docs/tasarim-dokumani/build.py

# Arka plan servisleri systemd kullanıcı birimi olarak (kalıcı)
services:
	scripts/install-services.sh

status:
	scripts/durum.sh
