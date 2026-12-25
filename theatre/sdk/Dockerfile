FROM ubuntu:22.04
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl xz-utils zstd bzip2 unzip cpio file python3 cmake make g++ locales \
    libegl1 libgl1 libxkbcommon0 libxcb1 \
    && locale-gen en_US.UTF-8 && rm -rf /var/lib/apt/lists/*
ENV LANG=en_US.UTF-8
ARG SDK_URL
RUN curl --fail --location --retry 2 "$SDK_URL" -o /tmp/sdk.sh \
    && chmod +x /tmp/sdk.sh && /tmp/sdk.sh -y -d /opt/rm-sdk && rm /tmp/sdk.sh
WORKDIR /workspace
