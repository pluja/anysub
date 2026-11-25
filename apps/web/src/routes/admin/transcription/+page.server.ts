import { fail } from "@sveltejs/kit";

import { requireAdminOrLogin } from "#lib/server/auth/session.ts";
import { db } from "#lib/server/db/index.ts";
import { modelInventoriesFor } from "#lib/server/models/inventory.ts";
import { modelTaskActions } from "#lib/server/models/task-actions.ts";
import {
  parseTranscriptionDefaults,
  readTranscriptionDefaults,
  updateInstanceSettings,
} from "#lib/server/settings/instance.ts";
import { transcriptionModelChoices } from "#lib/server/transcription/models.ts";
import { activeWorkerManifests } from "#lib/server/workers/presence.ts";
import { languageProblem } from "#lib/shared/transcription-models.ts";
import type { Actions, PageServerLoad } from "./$types";

export const load: PageServerLoad = ({ locals }) => {
  requireAdminOrLogin(locals);
  return {
    defaults: readTranscriptionDefaults(db),
    models: transcriptionModelChoices(db, activeWorkerManifests(db)),
    workers: modelInventoriesFor(db, "transcription"),
  };
};

export const actions: Actions = {
  ...modelTaskActions,
  save: async ({ locals, request }) => {
    requireAdminOrLogin(locals);
    const parsed = parseTranscriptionDefaults(await request.formData());
    if ("problem" in parsed) return fail(400, { problem: parsed.problem });
    const { model, language } = parsed.value;
    const defaultModel = transcriptionModelChoices(
      db,
      activeWorkerManifests(db),
    ).find((choice) => choice.key === model);
    const problem = defaultModel && languageProblem(defaultModel, language);
    if (problem) {
      return fail(400, {
        problem: {
          field: "language",
          message: `${problem} Choose another default language or model.`,
        },
      });
    }
    updateInstanceSettings(parsed.value);
    return { saved: true };
  },
};
