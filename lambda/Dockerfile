# ERA off-box PDF extract+embed Lambda (Phase 3). Container image (the deps —
# duckdb/pypdf/tiktoken/openai — exceed the 250MB zip limit, so we ship a container).
# Built for arm64 (Graviton Lambda: cheaper + native on Apple-Silicon build host).
FROM public.ecr.aws/lambda/python:3.12

# Python deps. duckdb is only needed because ingest_company imports it at module
# load (we reuse that module's extract/chunk/embed fns); the handler never touches it.
COPY lambda/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Pre-bake the tiktoken cl100k_base encoding into the image so cold starts don't
# depend on a network download (and the Lambda FS is read-only outside /tmp).
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken_cache
RUN mkdir -p /opt/tiktoken_cache && \
    python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

# Reuse the on-box pipeline module verbatim + the handler.
COPY ingest_company.py ${LAMBDA_TASK_ROOT}/ingest_company.py
COPY lambda/handler.py ${LAMBDA_TASK_ROOT}/handler.py

CMD [ "handler.handler" ]
