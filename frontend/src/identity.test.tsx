import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi, afterEach } from "vitest";
import { SignInPage } from "./pages";
import { api } from "./api";

afterEach(() => { vi.restoreAllMocks(); });

describe("identity contract regression", () => {
  it("renders roles from a valid identity response", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ actor_id: "demo-supervisor", organization_id: "org1", roles: ["supervisor"] }), { status: 200, headers: { "Content-Type": "application/json" } }) as Response);
    render(<SignInPage go={() => undefined} onToken={() => undefined} />);
    const input = document.querySelector('input[type="password"]') as HTMLInputElement;
    fireEvent.change(input, { target: { value: "tok" } });
    fireEvent.click(screen.getByText("Verify"));
    expect(await screen.findByText(/Roles: supervisor/)).toBeTruthy();
  });
  it("rejects non-JSON (SPA fallback HTML) instead of casting to Identity", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("<html<body</body</html>", { status: 200, headers: { "Content-Type": "text/html" } }) as Response);
    await expect(api.identity("tok")).rejects.toThrow(/non-JSON/);
  });
  it("rejects identity payload missing roles array", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ actor_id: "a", organization_id: "o" }), { status: 200, headers: { "Content-Type": "application/json" } }) as Response);
    await expect(api.identity("tok")).rejects.toThrow(/contract mismatch/);
  });
});
