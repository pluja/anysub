import {
  copyFile,
  mkdir,
  mkdtemp,
  readFile,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import Database from "better-sqlite3";
import { describe, expect, it } from "vitest";

import { migrateDatabase } from "#lib/server/db/migrate.ts";

const MIGRATIONS = resolve("migrations");

type Journal = { entries: { tag: string }[] };

// A migrations folder holding the migrations up to and including the one
// with this tag, as an instance installed back then would have applied.
async function migrationsThrough(lastTag: string): Promise<string> {
  const folder = await mkdtemp(join(tmpdir(), "anysub-migrations-"));
  await mkdir(join(folder, "meta"));
  const journal = JSON.parse(
    await readFile(join(MIGRATIONS, "meta/_journal.json"), "utf8"),
  ) as Journal;
  const last = journal.entries.findIndex((entry) => entry.tag === lastTag);
  if (last < 0) throw new Error(`No migration is tagged ${lastTag}.`);
  const entries = journal.entries.slice(0, last + 1);
  await writeFile(
    join(folder, "meta/_journal.json"),
    JSON.stringify({ ...journal, entries }),
  );
  for (const { tag } of entries) {
    await copyFile(join(MIGRATIONS, `${tag}.sql`), join(folder, `${tag}.sql`));
  }
  return folder;
}

function foundationOnly(): Promise<string> {
  return migrationsThrough("0000_foundation");
}

function seedFoundationInstance(sqlite: Database.Database): void {
  const run = (statement: string, ...values: unknown[]) =>
    sqlite.prepare(statement).run(...values);
  run(
    "insert into auth_users (id, name, email, created_at) values (?, ?, ?, ?)",
    "owner",
    "Owner",
    "owner@example.org",
    1_000,
  );
  run(
    "insert into auth_users (id, name, email, created_at) values (?, ?, ?, ?)",
    "later",
    "Later",
    "later@example.org",
    2_000,
  );
  run("insert into workspaces (id, name, slug) values ('w', 'W', 'w')");
  run(
    "insert into projects (id, workspace_id, name, created_by) values ('p', 'w', 'P', 'owner')",
  );
  run(
    `insert into jobs (id, workspace_id, project_id, kind, payload)
     values ('j', 'w', 'p', 'media_prepare', '{}')`,
  );
  run(
    `insert into media_derivatives (id, project_id, job_id, kind, storage_key,
       source_storage_key, media_type, size_bytes, schema_version, generator_version)
     values ('d', 'p', 'j', 'waveform', 'k', 's', 'application/json', 1, '1.0', '1.0')`,
  );
}

describe("migrateDatabase", () => {
  it("upgrades an existing instance without firing cascades", async () => {
    const sqlite = new Database(":memory:");
    migrateDatabase(sqlite, await foundationOnly());
    seedFoundationInstance(sqlite);

    migrateDatabase(sqlite, MIGRATIONS);

    expect(
      sqlite.prepare("select job_id from media_derivatives").get(),
    ).toEqual({ job_id: "j" });
    expect(
      sqlite.prepare("select id, role from auth_users order by id").all(),
    ).toEqual([
      { id: "later", role: "user" },
      { id: "owner", role: "admin" },
    ]);
    expect(sqlite.pragma("foreign_keys", { simple: true })).toBe(1);
  });

  it("moves a WhisperX default model to the same whisper.cpp model", async () => {
    const sqlite = new Database(":memory:");
    migrateDatabase(
      sqlite,
      await migrationsThrough("0007_translation_settings"),
    );
    sqlite
      .prepare(
        `insert into instance_settings (id, default_model, max_line_length, precision)
         values (1, 'whisperx:large-v3-turbo', 37, 'memory')`,
      )
      .run();

    migrateDatabase(sqlite, MIGRATIONS);

    expect(
      sqlite
        .prepare("select default_model, max_line_length from instance_settings")
        .get(),
    ).toEqual({
      default_model: "whispercpp:large-v3-turbo",
      max_line_length: 37,
    });
  });

  it("fails the WhisperX work no worker will take any more", async () => {
    const sqlite = new Database(":memory:");
    migrateDatabase(
      sqlite,
      await migrationsThrough("0007_translation_settings"),
    );
    seedFoundationInstance(sqlite);
    const run = (statement: string) => sqlite.prepare(statement).run();
    for (const adapter of ["whisperx", "whispercpp"]) {
      run(
        `insert into transcription_runs (id, project_id, status, adapter_id, model_id, created_by)
         values ('run-${adapter}', 'p', 'queued', '${adapter}', 'small', 'owner')`,
      );
      run(
        `insert into jobs (id, workspace_id, project_id, run_id, kind, state, payload)
         values ('job-${adapter}', 'w', 'p', 'run-${adapter}', 'transcribe', 'queued',
           '{"kind":"transcribe","adapterId":"${adapter}","modelId":"small"}')`,
      );
    }

    migrateDatabase(sqlite, MIGRATIONS);

    expect(
      sqlite
        .prepare(
          `select jobs.id, jobs.state, json_extract(jobs.error, '$.retryable') as retryable,
             transcription_runs.status
           from jobs join transcription_runs on transcription_runs.id = jobs.run_id
           order by jobs.id`,
        )
        .all(),
    ).toEqual([
      {
        id: "job-whispercpp",
        state: "queued",
        retryable: null,
        status: "queued",
      },
      { id: "job-whisperx", state: "failed", retryable: 0, status: "failed" },
    ]);
  });

  it("refuses to finish with broken references", async () => {
    const sqlite = new Database(":memory:");
    migrateDatabase(sqlite, await foundationOnly());
    sqlite.pragma("foreign_keys = OFF");
    sqlite
      .prepare(
        "insert into memberships (workspace_id, user_id, role) values ('none', 'none', 'owner')",
      )
      .run();

    expect(() => migrateDatabase(sqlite, MIGRATIONS)).toThrow(
      /broken references/,
    );
  });
});
