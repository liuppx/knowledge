import { afterEach, describe, expect, it, vi } from "vitest";
import { passportApi, tokenFromLogin } from "./api";

describe("tokenFromLogin", () => {
  it("requires the complete wallet identity token pair", () => {
    expect(tokenFromLogin({
      access_token: "access",
      token: "access",
      refresh_token: "refresh",
      wallet_address: "0x1111111111111111111111111111111111111111",
      expires_at: "2026-10-29T12:00:00Z",
      refresh_expires_at: "2026-11-05T12:00:00Z",
      did: "did:yeying:wid_test",
    })).toMatchObject({ access_token: "access", refresh_token: "refresh", did: "did:yeying:wid_test" });
  });

  it("rejects incomplete login responses", () => {
    expect(() => tokenFromLogin({ token: "access" })).toThrow("钱包登录未返回会话信息");
  });
});

describe("passportApi", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("uses the versioned public endpoints and explicit completion action", async () => {
    const calls: Array<[string, string | undefined]> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      calls.push([String(input), options?.method]);
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        text: async () => JSON.stringify({ session_id: "session-1", verify_url: "https://passport.example", status: "pending", expires_at: "2026-12-19T00:00:00Z" }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    await passportApi.createSession();
    await passportApi.getSession("session-1");
    await passportApi.completeSession("session-1");

    expect(calls).toEqual([
      ["/api/v2/public/passports/sessions", "POST"],
      ["/api/v2/public/passports/sessions/session-1", undefined],
      ["/api/v2/public/passports/sessions/session-1:complete", "POST"],
    ]);
  });
});
