.PHONY: test lint lab-up lab-down lab-reset lab-status mon-up mon-down exporter listen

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

exporter:
	agentnetops-exporter

listen:
	agentnetops listen
