ARG BASE=python:3.12-slim
FROM $BASE
COPY wheels /wheels
RUN python -m pip install --no-index --no-cache-dir --find-links=/wheels pytest==8.4.2
COPY worker.py /worker.py
USER 65534:65534
WORKDIR /repo
