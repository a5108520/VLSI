# Compiler worker image (UNTESTED in this environment: no Docker/Podman available
# when it was written). Runs the same entry point the CLI uses for
# `--isolation subprocess`:
#
#   docker run --rm --network=none -v "$PROJECT:/work:ro" -v "$OUT:/out" \
#       socrtl-compiler-worker --frontend slang --request /out/request.json --output /out/output.json
#
# Source is mounted read-only; the worker never needs to write to the project.
# GHDL is intentionally absent until Milestone 4.
FROM python:3.12-slim

RUN useradd --create-home --uid 10001 worker
WORKDIR /opt/socrtl
COPY pyproject.toml ./
COPY socrtl ./socrtl
RUN pip install --no-cache-dir .

USER worker
ENTRYPOINT ["python", "-m", "socrtl.workers.compile_worker"]
