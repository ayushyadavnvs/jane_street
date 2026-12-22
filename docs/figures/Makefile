# Figures for docs/WRITEUP.md and the website.
#   make            the waveform figures from the testbenches, then the decoder self-check
#   make check      only the decoder self-check (simulates what is missing)
#   make diagrams   the block diagrams, from diagrams/pbe-diagrams.html
#   make clean      remove the simulation outputs (build/), so the next make simulates again
# Needs iverilog (12) and python3. The benches run unchanged; see waves.py.
PY ?= python3

.PHONY: all waves check diagrams clean

all: waves check

waves:
	$(PY) waves.py

check:
	$(PY) waves.py --check

diagrams:
	$(PY) extract.py

clean:
	rm -rf build __pycache__
