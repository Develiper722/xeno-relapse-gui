# Xeno is implemented in Python and has no native build step.

.PHONY: all test run
all:
	@echo "Xeno uses local Python storage; no native build is required."

test: all
	/usr/bin/python3 -B -m unittest discover -s tests

run: all
	./Xeno
