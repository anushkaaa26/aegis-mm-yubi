IMAGE := aegis-mm
TEST_IMAGE := aegis-mm:test
PRESET ?= risk_adjusted
LOG ?=

.PHONY: run test bench report replay lint

run:
	docker build --target runtime -t $(IMAGE) .
	mkdir -p report
	docker run --rm --network none -v "$(CURDIR)/report:/app/report" $(IMAGE) aegis run --preset $(PRESET)

test:
	docker build --target test -t $(TEST_IMAGE) .
	docker run --rm --network none $(TEST_IMAGE) pytest

bench:
	docker build --target runtime -t $(IMAGE) .
	mkdir -p bench report
	docker run --rm --network none -v "$(CURDIR)/bench:/app/bench" -v "$(CURDIR)/report:/app/report" $(IMAGE) aegis bench --preset $(PRESET)

report:
	docker run --rm --network none -v "$(CURDIR)/report:/app/report" $(IMAGE) aegis report

replay:
	@if [ -z "$(LOG)" ]; then echo "Usage: make replay LOG=path/to/events.jsonl"; exit 1; fi
	docker build --target runtime -t $(IMAGE) .
	docker run --rm --network none -v "$(CURDIR):/work:ro" -v "$(CURDIR)/report:/app/report" $(IMAGE) aegis replay --log "/work/$(LOG)" --preset $(PRESET)

lint:
	docker build --target test -t $(TEST_IMAGE) .
	docker run --rm --network none $(TEST_IMAGE) sh -c "ruff check src tests && mypy src"
