# GPUs

A GPU transcribes several times faster than a CPU. The worker finds a GPU it can reach and uses it on its own, and falls back to the CPU when it finds none.

- **NVIDIA** cards run the CUDA worker image.
- **AMD, Intel and other cards**, built-in graphics included, run the normal worker image through Vulkan.

Neither path has been tested on many cards yet, so please [report](https://github.com/pluja/anysub/issues/new/choose) how it goes, good or bad.

## NVIDIA

### What you need

- A GTX 16 or RTX 20 series card or newer, or a data center card from the T4 on. For older cards, see [Older NVIDIA cards](#older-nvidia-cards).
- The [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) and a driver that supports CUDA 12.8.
- Docker. Podman isn't supported for the NVIDIA worker.

First check that Docker can see the GPU:

```sh
docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi
```

### Switch the worker to the GPU

Download the NVIDIA Compose file next to `compose.yaml`:

```sh
curl -fsSLO https://github.com/pluja/anysub/releases/latest/download/compose.cuda.yaml
```

Add this line to `.env`:

```sh
COMPOSE_FILE=compose.yaml:compose.cuda.yaml
```

Then start the stack:

```sh
docker compose up -d
```

Models you already downloaded still work. When you [upgrade](UPGRADING.md), update `compose.cuda.yaml` too.

The image carries ready-made GPU code for the RTX 30, 40 and 50 series. On other cards, the driver prepares it the first time a model runs, which takes a few extra minutes once.

### When the NVIDIA path fails

**`could not select device driver "nvidia"`.** The NVIDIA Container Toolkit is missing, or Docker has not picked it up. Install it, run `sudo nvidia-ctk runtime configure --runtime=docker`, and restart Docker.

**`ANYSUB_DEVICE=cuda, but the worker found no NVIDIA GPU`.** Run the `nvidia-smi` check above. If that fails too, the problem is the host setup. If it works, check the `COMPOSE_FILE` line in `.env`, and that `compose.cuda.yaml` is next to `compose.yaml`.

### Older NVIDIA cards

The published image leaves out cards older than the GTX 16 and RTX 20 series, because every card generation makes the image take longer to build. You can build a worker for yours. Look up its compute capability on [NVIDIA's list](https://developer.nvidia.com/cuda-gpus), for example 6.1 for a GTX 1080, and write it without the dot. Get the source and check out the tag of the version you run, such as `v4.5.0`:

```sh
git clone https://github.com/pluja/anysub.git
cd anysub
git checkout v4.5.0
```

Then add these lines to `.env` and start the stack:

```sh
COMPOSE_FILE=compose.yaml:compose.cuda.yaml:compose.build.yaml
ANYSUB_ACCELERATOR=cuda
ANYSUB_CUDA_ARCHITECTURES=61-real
```

```sh
docker compose up --build -d
```

The build takes a while. Cards from the Maxwell generation (GTX 900 series) on can work this way; older ones can't.

## AMD, Intel and other GPUs

### What you need

- Linux with the GPU's Mesa driver, which most distributions install by default. `ls /dev/dri` should list a `renderD128` file.
- Docker or Podman.

### Switch the worker to the GPU

Download the Vulkan Compose file next to `compose.yaml`:

```sh
curl -fsSLO https://github.com/pluja/anysub/releases/latest/download/compose.vulkan.yaml
```

The worker needs to join the group that owns the GPU. Add both lines to `.env`:

```sh
echo "COMPOSE_FILE=compose.yaml:compose.vulkan.yaml" >> .env
echo "ANYSUB_RENDER_GROUP=$(stat -c %g /dev/dri/renderD128)" >> .env
```

Then start the stack:

```sh
docker compose up -d
```

When you [upgrade](UPGRADING.md), update `compose.vulkan.yaml` too.

### When the Vulkan path fails

**`ANYSUB_DEVICE=vulkan, but the worker found no Vulkan GPU`.** Check that `ANYSUB_RENDER_GROUP` matches `stat -c %g /dev/dri/renderD128`. Then save a `compose.override.yaml` next to `compose.yaml` for the case that fits, and add it as the last file in `COMPOSE_FILE`: `COMPOSE_FILE=compose.yaml:compose.vulkan.yaml:compose.override.yaml`.

- On Fedora and other systems with SELinux, the container may be refused the device:

  ```yaml
  services:
    worker:
      security_opt: [label=disable]
  ```

- With rootless Podman, the group ID inside the container is not the host's render group. If `ls -l /dev/dri/renderD128` shows `crw-rw----` and your user is in that group (`id -nG`), let the worker keep your groups instead. This needs Podman's default `crun` runtime:

  ```yaml
  services:
    worker:
      group_add: !override [keep-groups]
  ```

## Check that the worker found the GPU

```sh
docker compose logs worker | grep "worker started"
```

It should show `device=cuda` or `device=vulkan` and your card's name. **Administration > Workers** shows it too.

With `compose.cuda.yaml` or `compose.vulkan.yaml`, the worker stops and logs why when it can't use the GPU, instead of running on the CPU.

**Out of memory.** Choose a smaller model.

## Go back to the CPU

Remove the `COMPOSE_FILE` line from `.env` and run `docker compose up -d`.
