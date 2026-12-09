import { describe, expect, it } from "vitest";

import { parseTranscriptionRequest } from "./enqueue";

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(values)) data.set(name, value);
  return data;
}

describe("parseTranscriptionRequest", () => {
  it("splits the model key and applies the defaults", () => {
    expect(
      parseTranscriptionRequest(form({ model: "whispercpp:large-v3" })),
    ).toEqual({
      adapterId: "whispercpp",
      modelId: "large-v3",
      language: null,
      audioTrack: null,
      options: { alignment: false, maxLineLength: 42 },
    });
  });

  it("reads the chosen audio track", () => {
    expect(
      parseTranscriptionRequest(
        form({ model: "whispercpp:small", audioTrack: "1" }),
      ).audioTrack,
    ).toBe(1);
  });

  it("keeps a trimmed prompt and leaves out a blank one", () => {
    expect(
      parseTranscriptionRequest(
        form({ model: "whispercpp:small", prompt: "  Anysub, whisper.cpp " }),
      ).options,
    ).toMatchObject({ prompt: "Anysub, whisper.cpp" });
    expect(
      parseTranscriptionRequest(
        form({ model: "whispercpp:small", prompt: " " }),
      ).options,
    ).not.toHaveProperty("prompt");
  });

  it("keeps an explicit language and alignment", () => {
    expect(
      parseTranscriptionRequest(
        form({
          model: "whispercpp:small",
          language: "pt-BR",
          alignment: "on",
          maxLineLength: "60",
        }),
      ),
    ).toMatchObject({
      language: "pt-BR",
      options: { alignment: true, maxLineLength: 60 },
    });
  });

  it.each([
    [{ model: "small" }, "Choose an available transcription model."],
    [
      { model: "a:b", language: "Portuguese" },
      "Choose a valid transcription language.",
    ],
    [{ model: "a:b", audioTrack: "-1" }, "Choose a valid audio track."],
    [{ model: "a:b", audioTrack: "1.5" }, "Choose a valid audio track."],
    [
      { model: "a:b", maxLineLength: "19" },
      "Maximum line length must be between 20 and 120 characters.",
    ],
    [
      { model: "a:b", prompt: "x".repeat(501) },
      "The prompt can be at most 500 characters.",
    ],
  ])("rejects %o with a 400", (values, message) => {
    expect(() => parseTranscriptionRequest(form(values))).toThrow(
      expect.objectContaining({ statusCode: 400, message }),
    );
  });
});
