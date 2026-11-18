.PHONY: test test-python check help

help:
	@echo "make test   - pytest in main/xiaozhi-server (default)"
	@echo "make check  - load data/.config.yaml and validate selected_module"
	@echo "make up     - build + start the standalone container"
	@echo "make logs   - follow container logs"

test: test-python

test-python:
	cd main/xiaozhi-server && python -m pytest -x -q

check:
	my_explorations/standalone/standalone.sh check

up:
	my_explorations/standalone/standalone.sh up

logs:
	my_explorations/standalone/standalone.sh logs
