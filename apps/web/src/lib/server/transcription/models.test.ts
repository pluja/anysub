import type {
  AdapterModel,
  WorkerHardware,
  WorkerManifest,
} from "@anysub/contracts";
import { describe, expect, it } from "vitest";

import {
  availableTranscriptionModels,
  detectedWorkerHardware,
  shortCpuName,
} from "#lib/server/transcription/models.ts";

const GIB = 1024 ** 3;

function model(
  id: string,
  overrides: Partial<AdapterModel> = {},
): AdapterModel {
  return {
    id,
    displayName: id,
    capabilities: ["transcribe", "align"],
    languages: "all",
    description: null,
    parameterCount: null,
    requiredVramBytes: null,
    recommendedRamBytes: null,
    downloadSizeBytes: null,
    downloaded: null,
    optionsSchema: {},
    ...overrides,
  };
}

function worker(
  hardware: WorkerHardware | null,
  models: AdapterModel[],
): WorkerManifest {
  return {
    protocolVersion: "1.1",
    workerId: "worker",
    name: "worker",
    version: "1.0.0",
    architecture: "x86_64",
    capabilities: {
      mediaPreparation: null,
      modelCache: null,
      remoteTranscription: null,
      translation: null,
    },
    adapters: [
      {
        protocolVersion: "1.1",
        id: "whispercpp",
        displayName: "whisper.cpp",
        version: "1",
        description: null,
        models,
      },
    ],
    hardware,
    modelStorage: null,
  };
}

function cpu(availableGib: number, totalGib = 16): WorkerHardware {
  return {
    device: "cpu",
    cpu: {
      model: "Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz",
      logicalCores: 8,
    },
    memory: { totalBytes: totalGib * GIB, availableBytes: availableGib * GIB },
    gpus: [],
  };
}

function vulkan(vramGib: number): WorkerHardware {
  return {
    device: "vulkan",
    cpu: { model: null, logicalCores: 16 },
    memory: { totalBytes: 32 * GIB, availableBytes: 24 * GIB },
    gpus: [
      {
        name: "AMD Radeon Graphics",
        backend: "vulkan",
        totalMemoryBytes: vramGib * GIB,
      },
    ],
  };
}

function cuda(vramGib: number): WorkerHardware {
  return {
    device: "cuda",
    cpu: { model: null, logicalCores: 16 },
    memory: { totalBytes: 32 * GIB, availableBytes: 24 * GIB },
    gpus: [
      { name: "Test GPU", backend: "cuda", totalMemoryBytes: vramGib * GIB },
    ],
  };
}

describe("available transcription models", () => {
  it("combines active worker manifests and deduplicates models", () => {
    const small = model("small", {
      downloadSizeBytes: 486_212_372,
      downloaded: true,
    });
    const models = availableTranscriptionModels([
      worker(null, [small]),
      worker(null, [{ ...small, downloaded: false }]),
    ]);

    expect(models).toEqual([
      expect.objectContaining({
        key: "whispercpp:small",
        adapterId: "whispercpp",
        modelId: "small",
        downloadSizeBytes: 486_212_372,
        downloaded: true,
        recommended: false,
        fit: "unknown",
      }),
    ]);
  });

  it("scores each model against the worker hardware", () => {
    const models = availableTranscriptionModels([
      worker(cpu(6, 8), [
        model("small", {
          parameterCount: 244_000_000,
          recommendedRamBytes: 4 * GIB,
          downloaded: false,
        }),
        model("medium", { recommendedRamBytes: 8 * GIB }),
      ]),
    ]);

    expect(models).toEqual([
      expect.objectContaining({
        modelId: "small",
        parameterCount: 244_000_000,
        fit: "good",
        fitLabel: "Runs well",
        downloaded: false,
        memoryRequirementBytes: 4 * GIB,
        memoryRequirementKind: "ram",
      }),
      expect.objectContaining({
        modelId: "medium",
        fit: "poor",
        fitLabel: "Not recommended",
        fitReason: expect.stringContaining("8.00 GiB"),
        memoryRequirementBytes: 8 * GIB,
        memoryRequirementKind: "ram",
      }),
    ]);
  });

  it("warns when a large model fits RAM but is likely slow on CPU", () => {
    const [medium] = availableTranscriptionModels([
      worker(cpu(12), [model("medium", { recommendedRamBytes: 8 * GIB })]),
    ]);

    expect(medium).toEqual(
      expect.objectContaining({
        fit: "caution",
        fitLabel: "May be slow",
        fitReason: expect.stringContaining("supported graphics card"),
        memoryRequirementBytes: 8 * GIB,
        memoryRequirementKind: "ram",
      }),
    );
  });

  it("recommends Large v3 Turbo when it fits a CUDA worker", () => {
    const [turbo] = availableTranscriptionModels([
      worker(cuda(4), [
        model("large-v3-turbo", {
          requiredVramBytes: 3 * GIB,
          recommendedRamBytes: 12 * GIB,
        }),
      ]),
    ]);

    expect(turbo).toEqual(
      expect.objectContaining({
        modelId: "large-v3-turbo",
        fit: "good",
        fitLabel: "Runs well",
        recommended: true,
        memoryRequirementBytes: 3 * GIB,
        memoryRequirementKind: "vram",
      }),
    );
  });

  it("scores a Vulkan worker by the memory of its graphics card", () => {
    const [turbo] = availableTranscriptionModels([
      worker(vulkan(16), [
        model("large-v3-turbo", {
          requiredVramBytes: 3 * GIB,
          recommendedRamBytes: 6 * GIB,
        }),
      ]),
    ]);

    expect(turbo).toEqual(
      expect.objectContaining({
        fit: "good",
        recommended: true,
        memoryRequirementBytes: 3 * GIB,
        memoryRequirementKind: "vram",
      }),
    );
  });

  it("scores a model without a graphics memory estimate against RAM", () => {
    const [translator] = availableTranscriptionModels([
      worker(vulkan(16), [
        model("madlad-400-3b", { recommendedRamBytes: 6 * GIB }),
      ]),
    ]);

    expect(translator).toEqual(
      expect.objectContaining({
        fit: "good",
        memoryRequirementBytes: 6 * GIB,
        memoryRequirementKind: "ram",
      }),
    );
  });

  it("does not take another backend's graphics card for the worker's own", () => {
    const hardware = cuda(12);
    const [turbo] = availableTranscriptionModels([
      worker({ ...hardware, device: "vulkan" }, [
        model("large-v3-turbo", { requiredVramBytes: 3 * GIB }),
      ]),
    ]);

    expect(turbo).toEqual(
      expect.objectContaining({
        fit: "poor",
        fitReason: "This worker has no usable graphics card.",
      }),
    );
  });

  it("carries the languages a model lists, and null for every language", () => {
    const models = availableTranscriptionModels([
      worker(cpu(12), [
        model("parakeet", { languages: ["en", "es"] }),
        model("small"),
      ]),
    ]);
    const languagesOf = (id: string) =>
      models.find((candidate) => candidate.modelId === id)?.languages;

    expect(languagesOf("parakeet")).toEqual(["en", "es"]);
    expect(languagesOf("small")).toBeNull();
  });

  it("names the graphics card a worker runs its models on", () => {
    expect(detectedWorkerHardware([worker(vulkan(16), [])])).toEqual([
      {
        kind: "gpu",
        name: "AMD Radeon Graphics",
        details: ["16.0 GiB VRAM", "24.0 GiB RAM free"],
      },
    ]);
  });

  it("reports structured detected hardware without duplicates", () => {
    const local = worker(cpu(12), []);

    expect(detectedWorkerHardware([local, local, worker(null, [])])).toEqual([
      {
        kind: "cpu",
        name: "Intel Core i7-10750H",
        details: ["8 threads", "12.0 GiB RAM free"],
      },
    ]);
  });

  it.each([
    ["AMD Ryzen 7 8845HS w/ Radeon 780M Graphics", "AMD Ryzen 7 8845HS"],
    ["AMD Ryzen 5 5600G with Radeon Graphics", "AMD Ryzen 5 5600G"],
    ["AMD Ryzen 9 5950X 16-Core Processor", "AMD Ryzen 9 5950X"],
    ["AMD EPYC 7763 64-Core Processor", "AMD EPYC 7763"],
    ["Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz", "Intel Core i7-10750H"],
    ["Intel(R) Xeon(R) CPU E5-2680 v4 @ 2.40GHz", "Intel Xeon CPU E5-2680 v4"],
    ["13th Gen Intel(R) Core(TM) i7-13700K", "13th Gen Intel Core i7-13700K"],
    ["QEMU Virtual CPU version 2.5+", "QEMU Virtual CPU version 2.5+"],
  ])("shortens the CPU name %s", (name, short) => {
    expect(shortCpuName(name)).toBe(short);
  });
});
