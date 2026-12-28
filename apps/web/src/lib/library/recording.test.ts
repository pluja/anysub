import { describe, expect, it } from "vitest";
import {
  formatRecordingTime,
  preferredRecordingType,
  recordingFilename,
} from "./recording";

describe("preferredRecordingType", () => {
  it("prefers WebM Opus when the browser supports it", () => {
    expect(preferredRecordingType(() => true)).toEqual({
      mimeType: "audio/webm;codecs=opus",
      extension: "webm",
    });
  });

  it("falls back to MP4 for Safari", () => {
    expect(
      preferredRecordingType((mimeType) => mimeType === "audio/mp4"),
    ).toEqual({ mimeType: "audio/mp4", extension: "m4a" });
  });

  it("returns null when nothing is supported", () => {
    expect(preferredRecordingType(() => false)).toBeNull();
  });
});

describe("recordingFilename", () => {
  it("names the file after the recording date and time", () => {
    expect(recordingFilename("webm", new Date(2026, 11, 29, 3, 5))).toBe(
      "recording-2026-12-29-0305.webm",
    );
  });
});

describe("formatRecordingTime", () => {
  it("formats elapsed seconds as minutes and seconds", () => {
    expect(formatRecordingTime(0)).toBe("0:00");
    expect(formatRecordingTime(65)).toBe("1:05");
    expect(formatRecordingTime(600)).toBe("10:00");
  });
});
