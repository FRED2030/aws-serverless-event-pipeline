.PHONY: install lint test tf-check scan check deploy smoke destroy

PY ?= python

install:
	$(PY) -m pip install -r requirements-dev.txt

lint:
	ruff check . && ruff format --check .

test:
	pytest

tf-check:
	cd infra && terraform fmt -check -recursive && terraform init -backend=false -input=false >/dev/null && terraform validate
	docker run --rm -v "$(CURDIR):/data" -w /data/infra --entrypoint sh ghcr.io/terraform-linters/tflint:v0.66.0 \
	  -c "tflint --config /data/.tflint.hcl --init >/dev/null && tflint --config /data/.tflint.hcl"

scan:
	docker run --rm -v "$(CURDIR):/w" -w /w bridgecrew/checkov:3.4.14 -d . --framework terraform github_actions

check: lint test tf-check scan

# Creates real (pay-per-use) AWS resources in your account.
deploy:
	cd infra && terraform init && terraform apply

smoke:
	$(PY) scripts/smoke_test.py

destroy:
	cd infra && terraform destroy
