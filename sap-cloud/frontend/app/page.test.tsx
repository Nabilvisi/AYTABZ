import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./StructuralViewport", () => ({
  default: () => <div data-testid="mock-viewport" />,
}));

import { getApiBaseUrl } from "../lib/api";
import HomePage from "./page";

describe("API config and HomePage", () => {
  const originalEnv = process.env.NEXT_PUBLIC_API_URL;
  let capturedBodies: Record<string, unknown[]>;

  beforeEach(() => {
    capturedBodies = {};
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:mock"),
      revokeObjectURL: vi.fn(),
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const path = url.replace(/^https?:\/\/[^/]+/, "");
        if (init?.body && typeof init.body === "string") {
          capturedBodies[path] = capturedBodies[path] ?? [];
          capturedBodies[path].push(JSON.parse(init.body));
        }

        if (path === "/health") {
          return new Response(JSON.stringify({ status: "ok" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (path === "/agent/run") {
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
              intent: "create",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/analysis/linear-static") {
          return new Response(
            JSON.stringify({
              load_case_id: "LC1",
              displacements: { J1: [0, 0, 0, 0, 0, 0], J2: [0, 0, 0, 0, 0, 0], J3: [0.0001, 0, 0, 0, 0, 0], J4: [0.0001, 0, 0, 0, 0, 0] },
              reactions: { J1: [0, 0, 45000, 0, 0, 0], J2: [0, 0, 45000, 0, 0, 0] },
              member_forces: { C1: [45000, 0, 0, 0, 0, 0], C2: [45000, 0, 0, 0, 0, 0], B1: [0, 0, 45000, 0, 30000, 0] },
              member_stations: {
                C1: { xi: [0, 1], x: [0, 3.5], P: [45000, 45000], V2: [0, 0], V3: [0, 0], T: [0, 0], M2: [0, 0], M3: [0, 0], disp: [[0, 0, 0], [0.0001, 0, 0]] },
                C2: { xi: [0, 1], x: [0, 3.5], P: [45000, 45000], V2: [0, 0], V3: [0, 0], T: [0, 0], M2: [0, 0], M3: [0, 0], disp: [[0, 0, 0], [0.0001, 0, 0]] },
                B1: { xi: [0, 1], x: [0, 6], P: [0, 0], V2: [0, 0], V3: [45000, -45000], T: [0, 0], M2: [30000, 30000], M3: [0, 0], disp: [[0.0001, 0, 0], [0.0001, 0, 0]] },
              },
              case_results: {
                LC1: {
                  displacements: { J3: [0.0001, 0, 0, 0, 0, 0] },
                  reactions: {},
                  member_forces: {},
                  member_stations: {},
                  area_stresses: { A1: { von_mises_top: 12e6, von_mises_bottom: 8e6 } },
                },
              },
              combinations: {
                ULS: {
                  displacements: { J3: [0.0002, 0, 0, 0, 0, 0] },
                  reactions: {},
                  member_forces: {},
                  member_stations: {},
                  area_stresses: { A1: { von_mises_top: 20e6, von_mises_bottom: 16e6 } },
                },
              },
              area_stresses: { A1: { von_mises_top: 12e6, von_mises_bottom: 8e6 } },
              max_displacement_m: 0.0001,
              max_displacement_joint: "J3",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/analysis/modal") {
          return new Response(
            JSON.stringify({
              frequencies: [4.79],
              periods: [0.209],
              participation_ratios: [92.3],
              mode_shapes: [{ J1: [0, 0, 0, 0, 0, 0], J2: [0, 0, 0, 0, 0, 0], J3: [1, 0, 0, 0, 0, 0], J4: [1, 0, 0, 0, 0, 0] }],
              member_mode_shapes: [{ C1: [[0, 0, 0], [1, 0, 0]], C2: [[0, 0, 0], [1, 0, 0]], B1: [[1, 0, 0], [1, 0, 0]] }],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/analysis/p-delta") {
          return new Response(
            JSON.stringify({
              converged: true,
              iterations: 3,
              roof_displacement: 0.00012,
              displacements: { J1: [0, 0, 0, 0, 0, 0], J2: [0, 0, 0, 0, 0, 0], J3: [0.00012, 0, 0, 0, 0, 0], J4: [0.00012, 0, 0, 0, 0, 0] },
              linear_max_displacement: 0.0001,
              amplification: 1.2,
              member_displacements: {},
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/analysis/pushover") {
          return new Response(
            JSON.stringify({
              roof_displacements: [0, 0.01, 0.02],
              base_shears: [0, 100000, 200000],
              converged: true,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/analysis/spectrum") {
          return new Response(
            JSON.stringify({
              periods: [0.209],
              frequencies: [4.79],
              participation_ratios: [92.3],
              pseudo_accelerations: [0.1],
              srss_base_shear: 12000,
              parameters: { sds: 0.8, sd1: 0.4, tl: 8, r: 8, ie: 1 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (path === "/export/s2k") {
          return new Response(JSON.stringify({ text: 'TABLE "PROGRAM CONTROL"\n' }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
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

  it("sends multi-turn conversation history on subsequent chat prompts", async () => {
    render(<HomePage />);
    const input = screen.getByLabelText("Engineering chat");

    fireEvent.change(input, { target: { value: "First turn prompt" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      expect(screen.getByText("Model validated and analyzed.")).toBeTruthy();
    });

    fireEvent.change(input, { target: { value: "Second turn follow up" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      expect(capturedBodies["/agent/run"]?.length).toBe(2);
    });

    const secondBody = capturedBodies["/agent/run"][1] as {
      history: { role: string; content: string }[];
    };
    expect(secondBody.history.some((m) => m.role === "user" && m.content === "First turn prompt")).toBe(true);
    expect(secondBody.history.some((m) => m.role === "assistant" && m.content === "Model validated and analyzed.")).toBe(true);
    expect(secondBody.history.every((m) => m.role === "user" || m.role === "assistant")).toBe(true);
  });

  it("switches displayed units and passes unit_system to /export/s2k", async () => {
    render(<HomePage />);
    fireEvent.click(screen.getByRole("tab", { name: /Joints/ }));
    const j2x = screen.getByLabelText("Joint J2 X") as HTMLInputElement;
    expect(j2x.value).toBe("6.000");

    fireEvent.change(screen.getByLabelText("Unit system"), { target: { value: "kip_ft_F" } });
    await waitFor(() => {
      expect((screen.getByLabelText("Joint J2 X") as HTMLInputElement).value).toBe("19.685");
    });

    fireEvent.click(screen.getByRole("button", { name: "Export .s2k" }));
    await waitFor(() => {
      expect(capturedBodies["/export/s2k"]?.length).toBe(1);
    });
    expect((capturedBodies["/export/s2k"][0] as { unit_system: string }).unit_system).toBe("kip_ft_F");
  });

  it("edits each combination factor against the selected load case", async () => {
    render(<HomePage />);
    fireEvent.click(screen.getByRole("tab", { name: /Combinations/ }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add" }));

    const factor = screen.getByLabelText(/LC1 factor/) as HTMLInputElement;
    fireEvent.change(factor, { target: { value: "1.2" } });
    fireEvent.blur(factor);

    await waitFor(() => {
      expect((screen.getByLabelText(/LC1 factor/) as HTMLInputElement).value).toBe("1.2");
    });
  });

  it("runs static/modal, p-delta, pushover, and spectrum from Analysis & Design tabs", async () => {
    render(<HomePage />);
    fireEvent.click(screen.getByRole("tab", { name: "Analysis & Design" }));

    fireEvent.click(screen.getByRole("button", { name: "Run Static & Modal" }));
    await waitFor(() => {
      expect(capturedBodies["/analysis/linear-static"]?.length).toBe(1);
      expect(capturedBodies["/analysis/modal"]?.length).toBe(1);
    });

    fireEvent.click(screen.getByRole("tab", { name: "Response Spectrum" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Spectrum" }));
    await waitFor(() => {
      expect(capturedBodies["/analysis/spectrum"]?.length).toBe(1);
    });
    const spBody = capturedBodies["/analysis/spectrum"][0] as { parameters: { sds: number } };
    expect(spBody.parameters.sds).toBe(0.8);

    fireEvent.click(screen.getByRole("tab", { name: "P-Delta" }));
    fireEvent.change(screen.getByLabelText("P-Delta load factor"), { target: { value: "1.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Run P-Delta" }));
    await waitFor(() => {
      expect(capturedBodies["/analysis/p-delta"]?.length).toBe(1);
      expect(screen.getByText(/Yes/)).toBeTruthy();
    });
    expect((capturedBodies["/analysis/p-delta"][0] as { load_factor: number }).load_factor).toBe(1.5);

    fireEvent.click(screen.getByRole("tab", { name: "Pushover" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Pushover" }));
    await waitFor(() => {
      const tbl = document.getElementById("pushover-table");
      expect(tbl?.querySelectorAll("tbody tr").length).toBe(3);
    });
  });

  it("switches viewport results across cases and combinations and shows shell stress controls", async () => {
    render(<HomePage />);
    fireEvent.click(screen.getByRole("tab", { name: "Analysis & Design" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Static & Modal" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Shell Stress" }).hasAttribute("disabled")).toBe(false);
    });

    fireEvent.click(screen.getByRole("button", { name: "Deformed Shape" }));
    const resultSelect = screen.getByLabelText("Result case or combination") as HTMLSelectElement;
    expect(resultSelect.value).toBe("case:LC1");
    fireEvent.change(resultSelect, { target: { value: "combo:ULS" } });
    expect(resultSelect.value).toBe("combo:ULS");

    fireEvent.click(screen.getByRole("button", { name: "Shell Stress" }));
    expect((screen.getByLabelText("Shell stress component") as HTMLSelectElement).value).toBe("von_mises_top");
    expect(screen.getByLabelText("Selected object details")).toBeTruthy();
  });

  it("supports inline joint coordinate editing and clears stale results", async () => {
    render(<HomePage />);
    fireEvent.click(screen.getByRole("tab", { name: "Analysis & Design" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Static & Modal" }));
    await waitFor(() => {
      expect(capturedBodies["/analysis/linear-static"]?.length).toBe(1);
    });

    fireEvent.click(screen.getByRole("tab", { name: "Database Tables" }));
    fireEvent.click(screen.getByRole("tab", { name: /Joints/ }));
    const j2x = screen.getByLabelText("Joint J2 X") as HTMLInputElement;
    fireEvent.change(j2x, { target: { value: "8" } });
    fireEvent.blur(j2x);

    await waitFor(() => {
      expect((screen.getByLabelText("Joint J2 X") as HTMLInputElement).value).toBe("8.000");
      expect(screen.getByText(/Model edited — solver results cleared/)).toBeTruthy();
    });
  });
});
