import { randomUUID } from "node:crypto";
import { mkdir, mkdtemp, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import type { AdapterModel, TranscriptionJobPayload } from "@anysub/contracts";
import { and, eq } from "drizzle-orm";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

const testState = vi.hoisted(() => ({ dataRoot: "" }));

vi.mock("#lib/server/env.ts", () => ({
  privateEnv: {
    databaseFile: ":memory:",
    get dataRoot() {
      return testState.dataRoot;
    },
  },
}));

import { db } from "#lib/server/db/index.ts";
import { jobs, projects, transcriptionRuns } from "#lib/server/db/schema.ts";
import { seedProject } from "#lib/server/db/testing/fixtures.ts";
import { enqueueTranscription } from "#lib/server/transcription/enqueue.ts";
import {
  connectWorker as connectManifest,
  enqueueRemote,
  onlyJob,
  remoteWorker,
  seedRemoteModel,
  TEST_API_KEY,
} from "#lib/server/db/testing/remote.ts";
import { workerArtifactsPath } from "#lib/server/storage/paths.ts";
import { recordWorkerPresence } from "#lib/server/workers/presence.ts";

beforeAll(async () => {
  testState.dataRoot = await mkdtemp(join(tmpdir(), "anysub-enqueue-"));
});
afterAll(() => rm(testState.dataRoot, { recursive: true, force: true }));

function connectWorker(
  optionsSchema: Record<string, unknown>,
  languages: AdapterModel["languages"] = "all",
): void {
  const model: AdapterModel = {
    id: "small",
    displayName: "Small",
    capabilities: ["transcribe"],
    languages,
    description: null,
    parameterCount: null,
    requiredVramBytes: null,
    recommendedRamBytes: null,
    downloadSizeBytes: null,
    downloaded: true,
    optionsSchema,
  };
  recordWorkerPresence(db, {
    protocolVersion: "1.1",
    workerId: randomUUID(),
    name: "local-worker",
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
        version: "1.0.0",
        description: null,
        models: [model],
      },
    ],
    hardware: null,
    modelStorage: null,
  });
}

async function transcribe(
  language: string | null = null,
): Promise<TranscriptionJobPayload["options"]> {
  const project = seedProject({ mediaOriginalKey: "media/source.wav" });
  await enqueueTranscription(project.projectId, project.userId, {
    adapterId: "whispercpp",
    modelId: "small",
    language,
    audioTrack: null,
    options: { alignment: true, maxLineLength: 42 },
  });
  const job = db.select({ payload: jobs.payload }).from(jobs).get();
  if (job?.payload.kind !== "transcribe") throw new Error("Expected a job");
  return job.payload.options;
}

describe("enqueueTranscription", () => {
  it("passes the chosen options a local model takes as they are", async () => {
    connectWorker({
      properties: {
        alignment: { type: "boolean" },
        maxLineLength: { type: "integer" },
      },
    });

    expect(await transcribe()).toEqual({ alignment: true, maxLineLength: 42 });
  });

  it("refuses a language the model doesn't know", async () => {
    connectWorker({ properties: {} }, ["en", "es", "pt"]);

    await expect(transcribe("ja")).rejects.toMatchObject({
      statusCode: 400,
      message: "Small doesn't know Japanese. Choose another language or model.",
    });
    expect(db.select().from(jobs).all()).toEqual([]);
  });

  it("drops options the local model does not take", async () => {
    connectWorker({ properties: { alignment: { type: "boolean" } } });
    const project = seedProject({ mediaOriginalKey: "media/source.wav" });

    await enqueueTranscription(project.projectId, project.userId, {
      adapterId: "whispercpp",
      modelId: "small",
      language: null,
      audioTrack: null,
      options: { alignment: true, maxLineLength: 42, prompt: "Anysub" },
    });

    const job = db.select({ payload: jobs.payload }).from(jobs).get();
    if (job?.payload.kind !== "transcribe") throw new Error("Expected a job");
    expect(job.payload.options).toEqual({ alignment: true });
  });

  it("leaves detection to the worker for a model with a language list", async () => {
    connectWorker({ properties: {} }, ["en", "es", "pt"]);

    await expect(transcribe(null)).resolves.toBeDefined();
  });
});

function projectWithTwoAudioTracks() {
  const project = seedProject({ mediaOriginalKey: "media/episode.mkv" });
  const audio = (index: number, language: string) => ({
    index,
    type: "audio",
    codec: "aac",
    language,
    title: null,
    audio: { channels: 2, channelLayout: "stereo" },
  });
  db.update(projects)
    .set({
      mediaFilename: "episode.mkv",
      mediaPreparationStatus: "completed",
      mediaProbe: { streams: [audio(1, "jpn"), audio(2, "eng")] },
    })
    .where(eq(projects.id, project.projectId))
    .run();
  return project;
}

function transcribeTrack(
  project: { projectId: string; userId: string },
  audioTrack: number | null,
) {
  return enqueueTranscription(project.projectId, project.userId, {
    adapterId: "whispercpp",
    modelId: "small",
    language: null,
    audioTrack,
    options: { alignment: true, maxLineLength: 42 },
  });
}

function jobsOf(projectId: string, kind: "transcribe" | "media_prepare") {
  return db
    .select({ state: jobs.state, payload: jobs.payload })
    .from(jobs)
    .where(and(eq(jobs.projectId, projectId), eq(jobs.kind, kind)))
    .all();
}

function queuePreparation(
  project: { workspaceId: string; projectId: string },
  audioTrack: number,
): string {
  return db
    .insert(jobs)
    .values({
      workspaceId: project.workspaceId,
      projectId: project.projectId,
      kind: "media_prepare",
      payload: {
        kind: "media_prepare",
        projectId: project.projectId,
        sourceStorageKey: "media/episode.mkv",
        sourceFilename: "episode.mkv",
        audioTrack,
      },
    })
    .returning({ id: jobs.id })
    .get().id;
}

describe("enqueueTranscription with an audio track", () => {
  it("prepares the chosen track and leaves other preparations running", async () => {
    connectWorker({ properties: {} });
    const project = projectWithTwoAudioTracks();
    const running = queuePreparation(project, 0);
    const staged = workerArtifactsPath(running);
    await mkdir(staged, { recursive: true });
    await writeFile(join(staged, "preview.mp4"), "partial");

    await transcribeTrack(project, 1);

    expect(jobsOf(project.projectId, "media_prepare")).toEqual([
      expect.objectContaining({
        state: "queued",
        payload: expect.objectContaining({ audioTrack: 0 }),
      }),
      expect.objectContaining({
        state: "queued",
        payload: expect.objectContaining({ audioTrack: 1 }),
      }),
    ]);
    expect(jobsOf(project.projectId, "transcribe")).toEqual([
      expect.objectContaining({
        payload: expect.objectContaining({ audioTrack: 1 }),
      }),
    ]);
    await expect(stat(staged)).resolves.toBeDefined();
  });

  it("transcribes the first track when the request names none", async () => {
    connectWorker({ properties: {} });
    const project = projectWithTwoAudioTracks();
    queuePreparation(project, 0);

    await transcribeTrack(project, null);

    expect(jobsOf(project.projectId, "media_prepare")).toHaveLength(1);
    expect(jobsOf(project.projectId, "transcribe")).toEqual([
      expect.objectContaining({
        payload: expect.objectContaining({ audioTrack: 0 }),
      }),
    ]);
  });

  it("waits for media preparation to read the file's tracks", async () => {
    connectWorker({ properties: {} });
    const project = seedProject({ mediaOriginalKey: "media/episode.mkv" });

    await expect(transcribeTrack(project, 1)).rejects.toThrow(
      "not known until media preparation reads it",
    );
  });

  it("refuses a track the file does not have", async () => {
    connectWorker({ properties: {} });
    const project = projectWithTwoAudioTracks();

    await expect(transcribeTrack(project, 2)).rejects.toThrow(
      "The file has no audio track 3.",
    );

    expect(
      db
        .select()
        .from(transcriptionRuns)
        .where(eq(transcriptionRuns.projectId, project.projectId))
        .all(),
    ).toEqual([]);
  });
});

describe("enqueueTranscription of a file without audio", () => {
  it("says the file has no audio", async () => {
    connectWorker({ properties: {} });
    const project = projectWithTwoAudioTracks();
    db.update(projects)
      .set({ mediaProbe: { streams: [{ index: 0, type: "video" }] } })
      .where(eq(projects.id, project.projectId))
      .run();

    await expect(transcribeTrack(project, 0)).rejects.toThrow(
      "The file has no audio.",
    );
  });
});

describe("enqueueTranscription with a remote model", () => {
  it("queue with only the options they take", async () => {
    connectManifest(remoteWorker(true));
    const { modelId } = seedRemoteModel();

    await enqueueRemote(modelId);

    const job = onlyJob();
    if (job.payload.kind !== "transcribe") throw new Error("Expected a job");
    expect(job.payload.options).toEqual({ maxLineLength: 32 });
    expect(JSON.stringify(job.payload)).not.toContain(TEST_API_KEY);
  });
});
