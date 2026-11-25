import { describe, expect, it } from "vitest";

import {
  defaultModelKey,
  modelKey,
  parseModelKey,
  speaksLanguage,
} from "./transcription-models";

function model(key: string, modelId: string, recommended = false) {
  return { key, modelId, recommended };
}

describe("parseModelKey", () => {
  it("reads back the parts of a model key", () => {
    expect(parseModelKey(modelKey("whispercpp", "large-v3"))).toEqual({
      adapterId: "whispercpp",
      modelId: "large-v3",
    });
  });

  it.each(["small", ":small", "whispercpp:", ""])("rejects %j", (key) => {
    expect(parseModelKey(key)).toBeNull();
  });
});

describe("defaultModelKey", () => {
  it("prefers the recommended model", () => {
    expect(
      defaultModelKey([model("a", "small"), model("b", "large", true)]),
    ).toBe("b");
  });

  it("falls back to small, then to the first model", () => {
    expect(defaultModelKey([model("a", "tiny"), model("b", "small")])).toBe(
      "b",
    );
    expect(defaultModelKey([model("a", "tiny"), model("b", "base")])).toBe("a");
  });

  it("is empty without models", () => {
    expect(defaultModelKey([])).toBe("");
  });
});

describe("speaksLanguage", () => {
  const european = { languages: ["en", "es", "pt"] };

  it("takes any language for a model without a list", () => {
    expect(speaksLanguage({ languages: null }, "ja")).toBe(true);
  });

  it("checks a model's list by the exact code the worker receives", () => {
    expect(speaksLanguage(european, "es")).toBe(true);
    expect(speaksLanguage(european, "ja")).toBe(false);
    expect(speaksLanguage(european, "pt-BR")).toBe(false);
  });

  it("leaves detection to the worker", () => {
    expect(speaksLanguage(european, null)).toBe(true);
  });
});
