import { DEFAULT_MAX_LINE_LENGTH } from "./limits";

export const AUTOMATIC_MODEL = "auto";
export const CUSTOM_UPLOAD_LIMIT = "custom";

export const MIN_LINE_LENGTH = 20;
export const MAX_LINE_LENGTH = 120;

export const GIB = 1024 ** 3;
export const DEFAULT_MAX_UPLOAD_BYTES = 500 * GIB;
export const MIN_UPLOAD_LIMIT_GIB = 1;
export const MAX_UPLOAD_LIMIT_GIB = 10 * 1024;
export const UPLOAD_LIMIT_PRESETS_GIB = [5, 25, 100, 500, 2048] as const;

export type TranscriptionDefaults = {
  // "adapterId:modelId", or null for the best fit for the connected hardware.
  model: string | null;
  // null detects the spoken language.
  language: string | null;
  alignment: boolean;
  maxLineLength: number;
};

// The provider's chat model that translates, next to any local model. The
// model is ignored without its provider.
export type TranslationSettings = {
  translationProviderId: string | null;
  translationModel: string | null;
};

export type InstanceSettings = TranscriptionDefaults &
  TranslationSettings & {
    maxUploadBytes: number;
  };

export const DEFAULT_INSTANCE_SETTINGS: InstanceSettings = {
  model: null,
  language: null,
  alignment: true,
  maxLineLength: DEFAULT_MAX_LINE_LENGTH,
  maxUploadBytes: DEFAULT_MAX_UPLOAD_BYTES,
  translationProviderId: null,
  translationModel: null,
};
