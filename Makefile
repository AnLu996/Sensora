.PHONY: up down logs test lint \
        tf-init tf-apply tf-destroy \
        edge-run edge-load \
        ml-train ml-evaluate \
        help

# ── Docker stack ──────────────────────────────────────────────────────────────
up:
	docker compose up -d --build

down:
	docker compose down -v

logs:
	docker compose logs -f

# ── Tests ─────────────────────────────────────────────────────────────────────
test:
	python -m pytest edge/tests/ fog/tests/ ml/tests/ cloud/tests/ control-plane/tests/ \
	       -v --tb=short --cov=. --cov-report=term-missing

lint:
	python -m py_compile shared/schemas/events.py shared/config.py
	@echo "Lint OK"

# ── Terraform / LocalStack ────────────────────────────────────────────────────
tf-init:
	cd infrastructure/terraform && tflocal init

tf-apply:
	cd infrastructure/terraform && \
	  tflocal apply -var-file=environments/local.tfvars -auto-approve

tf-destroy:
	cd infrastructure/terraform && \
	  tflocal destroy -var-file=environments/local.tfvars -auto-approve

tf-apply-aws:
	cd infrastructure/terraform && \
	  terraform apply -var-file=environments/academy.tfvars

# ── Edge simulator ────────────────────────────────────────────────────────────
edge-run:
	python -m edge.simulator --buildings 3 --rooms 4 --verbose

edge-load-100:
	python -m edge.load_generator --sensors 100 --duration 60

edge-load-500:
	python -m edge.load_generator --sensors 500 --duration 60

edge-load-1000:
	python -m edge.load_generator --sensors 1000 --duration 60

# ── ML ────────────────────────────────────────────────────────────────────────
ml-dataset:
	python ml/generate_dataset.py

ml-train:
	python ml/train.py

ml-evaluate:
	python ml/evaluate.py

ml-all: ml-dataset ml-train ml-evaluate

# ── Help ──────────────────────────────────────────────────────────────────────
help:
	@echo "CampusPulse — targets disponibles:"
	@echo "  up / down / logs          Docker Compose stack"
	@echo "  test                      Todos los tests Python"
	@echo "  tf-init / tf-apply / tf-destroy   Terraform LocalStack"
	@echo "  tf-apply-aws              Terraform AWS Academy"
	@echo "  edge-run                  Simulador Edge (3 edificios, verbose)"
	@echo "  edge-load-100/500/1000    Generador de carga"
	@echo "  ml-dataset / ml-train / ml-evaluate / ml-all"
