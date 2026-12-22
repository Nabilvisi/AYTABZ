import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./StructuralViewport", () => ({
  default: () => <div data-testid="mock-viewport" />,
}));

import { getApiBaseUrl } from "../lib/api";
import HomePage from "./page";

describe("API config and HomePage", () => {
  const originalEnv = process.env.NEXT_PUBLIC_API_URL;

  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.endsWith("/agent/run")) {
          return new Response(
            JSON.stringify({
              message: "Model validated and analyzed.",
              model: {
                name: "Test Frame",
                units: "SI",
                restraints: [{ id: "FIX", fixed: [true, true, true, true, true, true] }],
                frame_sections: [
                  { kind: "w_shape", id: "W18X50", material_id: "STEEL", designation: "W18X50" },
                ],
                joints: [
                  { id: "J1", position: [0, 0, 0], restraint_id: "FIX" },
                  { id: "J2", position: [6, 0, 3.5] },
                ],
                frames: [{ id: "B1", joint_i_id: "J1", joint_j_id: "J2", section_id: "W18X50" }],
              },
              tools_invoked: ["create_model_from_spec", "run_analysis", "run_steel_design"],
              citations: ["6-DOF Direct Stiffness Solver"],
              analysis_summary: {
                max_displacement_m: 0.0042,
                fundamental_frequency_hz: 3.15,
                fundamental_period_s: 0.317,
                member_forces: { B1: [1000, 0, -500, 0, 2000, 0] },
              },
              design_checks: [
                {
                  member_id: "B1",
                  axial_demand: 1000,
                  moment_demand: 2000,
                  capacity: 3270600,
                  ratio: 0.42,
                  status: "PASS",
                },
              ],
              provider_used: "deterministic",
            }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            },
          );
        }
        return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
      }),
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    if (originalEnv === undefined) {
      delete process.env.NEXT_PUBLIC_API_URL;
    } else {
      process.env.NEXT_PUBLIC_API_URL = originalEnv;
    }
  });

  it("renders the studio title", () => {
    render(<HomePage />);

    expect(screen.getByRole("heading", { name: "SAP Cloud" })).toBeTruthy();
  });

  it("respects NEXT_PUBLIC_API_URL and strips trailing slashes", () => {
    process.env.NEXT_PUBLIC_API_URL = "https://sap-api.example.com///";
    expect(getApiBaseUrl()).toBe("https://sap-api.example.com");

    delete process.env.NEXT_PUBLIC_API_URL;
    expect(getApiBaseUrl()).toBe("http://localhost:8000");
  });

  it("calls /agent/run using NEXT_PUBLIC_API_URL and displays verified results", async () => {
    process.env.NEXT_PUBLIC_API_URL = "https://api.sap-cloud.test";
    render(<HomePage />);

    const input = screen.getByLabelText("Engineering chat");
    fireEvent.change(input, { target: { value: "Create a 6 m steel frame and check design" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByText("Model validated and analyzed.")).toBeTruthy();
    });

    expect(fetch).toHaveBeenCalledWith(
      "https://api.sap-cloud.test/agent/run",
      expect.objectContaining({ method: "POST" }),
    );
    const table = document.getElementById("member-table");
    expect(table).toBeTruthy();
    expect(table?.textContent).toContain("W18X50");
    expect(table?.textContent).toContain("0.42");
    expect(table?.textContent).toContain("PASS");
  });
});
