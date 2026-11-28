import { describe, expect, it } from "vitest";
import { personaLabel, personaOf } from "./persona";

describe("persona", () => {
  it("takes the part before the last dash for agents", () => {
    expect(personaOf("news-hawk-0291", "AGENT")).toBe("news-hawk");
    expect(personaOf("quiet-quant-0502")).toBe("quiet-quant");
  });
  it("ignores humans and names without a number suffix", () => {
    expect(personaOf("alice", "HUMAN")).toBeNull();
    expect(personaOf("news-hawk-0291", "HUMAN")).toBeNull();
    expect(personaOf("bob-smith", "AGENT")).toBeNull();
  });
  it("labels groups", () => {
    expect(personaLabel("news-hawk")).toBe("News hawks");
    expect(personaLabel("thrill-seeker")).toBe("Thrill seekers");
    expect(personaLabel(null)).toBe("—");
  });
});
