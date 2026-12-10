.PHONY: install check lint format typecheck test data validate profile deal excel

install:
	pip install -e ".[dev]"
	pre-commit install

check: lint typecheck test

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

typecheck:
	mypy

test:
	pytest --cov --cov-report=term-missing

data:
	pa download --source all --out data/raw

validate:
	pa validate --root data/raw

profile:
	pa profile --root data/raw --out data/reports

deal:
	pa deal-example

# Rebuilds the workbook. Open it in Excel and save once so results are stored,
# then run `make test` to confirm the Python tie-out.
excel:
	python excel/build_deal_engine.py
