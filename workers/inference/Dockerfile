# Dependabot reads these literal tags. Keep the Python tag equal to
# .python-version and the uv tag equal to the setup-uv version in CI; a test
# fails when they drift.
ARG ANYSUB_ACCELERATOR=cpu
ARG ANYSUB_LOCAL_MODELS=true
# Every engine build stage clones these. A tag can move, so the build stops
# unless it names the expected commit.
ARG WHISPER_CPP_VERSION=v1.9.6
ARG WHISPER_CPP_COMMIT=96ec4d9823e9d0211944172da35f9f29134af990
ARG AUDIO_CPP_VERSION=v0.9.8
ARG AUDIO_CPP_COMMIT=423d43fc58b0ba993bbf23348b1bf2176c6f9c26

FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

# whisper.cpp transcribes with Whisper, and audio.cpp runs Parakeet, Silero
# voice detection and the Qwen3 aligner. Both are portable builds:
# ggml picks the fastest CPU kernels at runtime and loads each GPU backend only
# when its driver is present, so one image runs with or without a GPU.
# audio.cpp builds only the models the worker runs: the Qwen3 aligner and
# Parakeet, with Silero voice detection from its core.
FROM docker.io/library/python:3.12.16-slim-trixie AS engines-build-cpu

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
      build-essential cmake git ca-certificates libvulkan-dev glslc spirv-headers \
    && rm -rf /var/lib/apt/lists/*

ARG WHISPER_CPP_VERSION
ARG WHISPER_CPP_COMMIT
ARG AUDIO_CPP_VERSION
ARG AUDIO_CPP_COMMIT
RUN git clone --depth 1 --branch "$WHISPER_CPP_VERSION" https://github.com/ggml-org/whisper.cpp /src/whisper.cpp \
    && test "$(git -C /src/whisper.cpp rev-parse HEAD)" = "$WHISPER_CPP_COMMIT" \
    && cmake -S /src/whisper.cpp -B /build/whisper.cpp -DCMAKE_BUILD_TYPE=Release \
      -DGGML_NATIVE=OFF -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON -DGGML_VULKAN=ON \
      -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DCMAKE_BUILD_RPATH='$ORIGIN' \
    && cmake --build /build/whisper.cpp -j"$(nproc)" --target whisper-cli
RUN git clone --depth 1 --recurse-submodules --shallow-submodules --branch "$AUDIO_CPP_VERSION" \
      https://github.com/0xShug0/audio.cpp /src/audio.cpp \
    && test "$(git -C /src/audio.cpp rev-parse HEAD)" = "$AUDIO_CPP_COMMIT" \
    && cmake -S /src/audio.cpp -B /build/audio.cpp -DCMAKE_BUILD_TYPE=Release \
      -DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=qwen3_forced_aligner,parakeet_tdt \
      -DENGINE_ENABLE_VULKAN=ON -DENGINE_ENABLE_NATIVE_CPU=OFF -DENGINE_ENABLE_CPU_ALL_VARIANTS=ON \
      -DCMAKE_BUILD_RPATH='$ORIGIN' \
    && cmake --build /build/audio.cpp -j"$(nproc)" --target audiocpp_cli

# The CUDA image runs on NVIDIA GPUs only. Keep the CUDA version equal to the
# NVIDIA libraries in the cuda extra of pyproject.toml. NCCL only splits a model
# across several GPUs, and the image does not ship it.
FROM docker.io/nvidia/cuda:12.8.1-devel-ubuntu24.04 AS engines-build-cuda

# Every architecture adds to a build that already takes long. Turing PTX runs
# on every card from the GTX 16 and RTX 20 series up, compiled by the driver on
# first use; RTX 30 and RTX 50 code runs as built, and RTX 30 code on RTX 40
# cards too. Older cards need a build of their own, see docs/GPU.md.
ARG ANYSUB_CUDA_ARCHITECTURES="75-virtual;86-real;120a-real"

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ARG WHISPER_CPP_VERSION
ARG WHISPER_CPP_COMMIT
ARG AUDIO_CPP_VERSION
ARG AUDIO_CPP_COMMIT
RUN git clone --depth 1 --branch "$WHISPER_CPP_VERSION" https://github.com/ggml-org/whisper.cpp /src/whisper.cpp \
    && test "$(git -C /src/whisper.cpp rev-parse HEAD)" = "$WHISPER_CPP_COMMIT" \
    && cmake -S /src/whisper.cpp -B /build/whisper.cpp -DCMAKE_BUILD_TYPE=Release \
      -DGGML_NATIVE=OFF -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON -DGGML_CUDA=ON -DGGML_CUDA_NCCL=OFF \
      -DCMAKE_CUDA_ARCHITECTURES="$ANYSUB_CUDA_ARCHITECTURES" \
      -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DCMAKE_BUILD_RPATH='$ORIGIN' \
    && cmake --build /build/whisper.cpp -j"$(nproc)" --target whisper-cli
RUN git clone --depth 1 --recurse-submodules --shallow-submodules --branch "$AUDIO_CPP_VERSION" \
      https://github.com/0xShug0/audio.cpp /src/audio.cpp \
    && test "$(git -C /src/audio.cpp rev-parse HEAD)" = "$AUDIO_CPP_COMMIT" \
    && cmake -S /src/audio.cpp -B /build/audio.cpp -DCMAKE_BUILD_TYPE=Release \
      -DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=qwen3_forced_aligner,parakeet_tdt \
      -DENGINE_ENABLE_CUDA=ON -DGGML_CUDA_NCCL=OFF -DENGINE_ENABLE_NATIVE_CPU=OFF -DENGINE_ENABLE_CPU_ALL_VARIANTS=ON \
      -DCMAKE_CUDA_ARCHITECTURES="$ANYSUB_CUDA_ARCHITECTURES" \
      -DCMAKE_BUILD_RPATH='$ORIGIN' \
    && cmake --build /build/audio.cpp -j"$(nproc)" --target audiocpp_cli

FROM docker.io/library/python:3.12.16-slim-trixie AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# The runtime stage starts from engines-<local models>-<accelerator>. A worker
# without local models has no engines to add.
FROM base AS engines-true-cpu

ENV PATH="/opt/whisper.cpp:/opt/audio.cpp:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 libvulkan1 mesa-vulkan-drivers \
    && rm -rf /var/lib/apt/lists/*

COPY --from=engines-build-cpu /build/whisper.cpp/bin /opt/whisper.cpp
COPY --from=engines-build-cpu /build/audio.cpp/bin /opt/audio.cpp
COPY --from=engines-build-cpu /src/audio.cpp/assets/framework/models/silero_vad /opt/audio.cpp/silero_vad
RUN whisper-cli --help > /dev/null \
    && ffmpeg -v error -f lavfi -i anullsrc=r=16000:cl=mono -t 1 /tmp/silence.wav \
    && audiocpp_cli --task vad --family silero_vad --model /opt/audio.cpp/silero_vad \
      --backend cpu --audio /tmp/silence.wav --vad-chunks-out /tmp/windows.json > /dev/null \
    && rm /tmp/silence.wav /tmp/windows.json

FROM base AS engines-true-cuda

# The driver compiles PTX for the card on first use. Keeping its cache in the
# model volume does that once instead of after every container restart.
ENV PATH="/opt/whisper.cpp:/opt/audio.cpp:$PATH" \
    CUDA_CACHE_PATH=/models/cuda-cache \
    CUDA_CACHE_MAXSIZE=4294967296

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=engines-build-cuda /build/whisper.cpp/bin /opt/whisper.cpp
COPY --from=engines-build-cuda /build/audio.cpp/bin /opt/audio.cpp
COPY --from=engines-build-cuda /src/audio.cpp/assets/framework/models/silero_vad /opt/audio.cpp/silero_vad
RUN whisper-cli --help > /dev/null \
    && ffmpeg -v error -f lavfi -i anullsrc=r=16000:cl=mono -t 1 /tmp/silence.wav \
    && audiocpp_cli --task vad --family silero_vad --model /opt/audio.cpp/silero_vad \
      --backend cpu --audio /tmp/silence.wav --vad-chunks-out /tmp/windows.json > /dev/null \
    && rm /tmp/silence.wav /tmp/windows.json

FROM base AS engines-false-cpu

FROM base AS engines-false-cuda

# Compose bind-mounts the sources and sets the command, see compose.dev.yaml.
# The project installs on the first `uv run` inside the container.
FROM engines-true-cpu AS development

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /workspace

COPY workers/inference/pyproject.toml workers/inference/README.md workers/inference/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --extra local

FROM base AS builder

ARG ANYSUB_ACCELERATOR
# false leaves out the local models. That worker prepares media and
# transcribes only with the external providers set up under Administration.
ARG ANYSUB_LOCAL_MODELS

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

RUN case "$ANYSUB_LOCAL_MODELS-$ANYSUB_ACCELERATOR" in \
      true-cpu|true-cuda|false-cpu) ;; \
      *) echo "ANYSUB_LOCAL_MODELS must be true or false, ANYSUB_ACCELERATOR cpu or cuda, and the worker without local models has no CUDA build" >&2; exit 1 ;; \
    esac

COPY workers/inference/pyproject.toml workers/inference/README.md workers/inference/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$ANYSUB_LOCAL_MODELS" = true ]; then set -- --extra local; fi \
    && if [ "$ANYSUB_ACCELERATOR" = cuda ]; then set -- "$@" --extra cuda; fi \
    && uv sync --locked --no-dev "$@" --no-install-project --no-editable

COPY workers/inference/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$ANYSUB_LOCAL_MODELS" = true ]; then set -- --extra local; fi \
    && if [ "$ANYSUB_ACCELERATOR" = cuda ]; then set -- "$@" --extra cuda; fi \
    && uv sync --locked --no-dev "$@" --no-editable

FROM engines-${ANYSUB_LOCAL_MODELS}-${ANYSUB_ACCELERATOR} AS runtime

ARG ANYSUB_ACCELERATOR
ARG ANYSUB_LOCAL_MODELS

ENV PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/models/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1

RUN groupadd --system --gid 10001 anysub \
    && useradd --system --uid 10001 --gid anysub --home-dir /app anysub \
    && mkdir -p /app /data /models \
    && chown -R anysub:anysub /app /data /models

COPY --from=builder --chown=anysub:anysub /app/.venv /app/.venv

# The CUDA libraries install inside the virtual environment, outside the
# system loader path. libcuda comes from the host driver at runtime.
RUN if [ "$ANYSUB_ACCELERATOR" = cuda ]; then \
      set -e; \
      site_packages=$(/app/.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))'); \
      for library in cublas cuda_runtime; do \
        test -d "$site_packages/nvidia/$library/lib"; \
        echo "$site_packages/nvidia/$library/lib" >> /etc/ld.so.conf.d/anysub-nvidia.conf; \
      done; \
      ldconfig; \
      for backend in /opt/whisper.cpp/libggml-cuda.so /opt/audio.cpp/libggml-cuda.so; do \
        missing=$(ldd "$backend" | grep 'not found' | grep -v 'libcuda\.so' || true); \
        if [ -n "$missing" ]; then echo "$backend misses $missing" >&2; exit 1; fi; \
      done; \
    fi

RUN ["/app/.venv/bin/anysub-adapters"]
RUN if [ "$ANYSUB_LOCAL_MODELS" = true ]; then \
      /app/.venv/bin/python -c "from anysub_worker.registry import AdapterRegistry; ids = [adapter.manifest.id for adapter in AdapterRegistry.discover().adapters]; assert ids == ['madlad', 'parakeet', 'whispercpp'], ids; print('Local model adapters verified')"; \
    else \
      /app/.venv/bin/python -c "import shutil; from importlib.util import find_spec; import anysub_worker.remote.transcribe; assert find_spec('ctranslate2') is None and shutil.which('whisper-cli') is None; print('Remote-only runtime verified')"; \
    fi

WORKDIR /app
USER anysub

CMD ["anysub-worker"]
