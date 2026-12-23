// @vitest-environment node
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("unit-conversion parity", () => {
  it("keeps frontend/lib/unit-conversion.ts byte-identical to shared/unit-conversion.ts", () => {
    const sharedPath = fileURLToPath(new URL("../../shared/unit-conversion.ts", import.meta.url));
    const localPath = fileURLToPath(new URL("./unit-conversion.ts", import.meta.url));
    expect(readFileSync(localPath, "utf8")).toBe(readFileSync(sharedPath, "utf8"));
  });
});
