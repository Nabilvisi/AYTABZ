import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./StructuralViewport", () => ({
  default: () => <div data-testid="mock-viewport" />,
}));

import HomePage from "./page";

describe("HomePage", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders the studio title", () => {
    render(<HomePage />);

    expect(screen.getByRole("heading", { name: "SAP Cloud" })).toBeTruthy();
  });
});
