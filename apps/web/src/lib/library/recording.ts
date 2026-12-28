// Browsers record in different containers: Chrome and Firefox produce WebM
// or Ogg Opus, Safari produces MP4. All of them are accepted uploads, and
// the worker decodes with FFmpeg, so the first supported type wins.
const RECORDING_TYPES = [
  { mimeType: "audio/webm;codecs=opus", extension: "webm" },
  { mimeType: "audio/webm", extension: "webm" },
  { mimeType: "audio/ogg;codecs=opus", extension: "ogg" },
  { mimeType: "audio/mp4", extension: "m4a" },
  ] as const;

export type RecordingType = (typeof RECORDING_TYPES)[number];

export function preferredRecordingType(
  isTypeSupported: (mimeType: string) => boolean,
): RecordingType | null {
  return RECORDING_TYPES.find((type) => isTypeSupported(type.mimeType)) ?? null;
}

export function recordingFilename(extension: string, now: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  const date = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}${pad(now.getMinutes())}`;
  return `recording-${date}-${time}.${extension}`;
}

export function formatRecordingTime(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}
