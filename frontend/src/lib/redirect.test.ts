import { describe, expect, it } from "vitest";

import { DEFAULT_AFTER_LOGIN, loginPathFor, safeNext } from "./redirect";

const ORIGIN = "http://localhost:5173";

describe("safeNext accepts same-origin paths", () => {
  it.each([
    ["/applications/12", "/applications/12"],
    ["/applications?status=approved&page=2", "/applications?status=approved&page=2"],
    ["/jobs#top", "/jobs#top"],
    ["http://localhost:5173/applications/3", "/applications/3"],
    ["/applications%2012", "/applications%2012"],
  ])("%s", (raw, expected) => {
    expect(safeNext(raw, ORIGIN)).toBe(expected);
  });
});

describe("safeNext rejects everything else", () => {
  it.each([
    [""],
    ["https://evil.example/"],
    ["//evil.example"],
    ["/\\evil.example"],
    ["\\\\evil.example"],
    ["/%5Cevil.example"],
    ["%2F%2Fevil.example"],
    ["/%2F%2Fevil.example"],
    ["%252F%252Fevil.example"],
    ["/%09/evil.example"],
    ["/\tevil.example"],
    ["/\nevil.example"],
    [" //evil.example"],
    ["javascript:alert(1)"],
    ["%6Aavascript:alert(1)"],
    ["http://localhost:5173.evil.example/"],
    ["http://localhost:5173@evil.example/"],
    ["http://localhost:5174/"],
    ["https://localhost:5173/"],
    ["%E0%A4%A"],
    ["/login?next=/x"],
    ["%25252525252F%25252525252Fevil.example"],
  ])("%j", (raw) => {
    expect(safeNext(raw, ORIGIN)).toBe(DEFAULT_AFTER_LOGIN);
  });

  it("missing", () => {
    expect(safeNext(null, ORIGIN)).toBe(DEFAULT_AFTER_LOGIN);
    expect(safeNext(undefined, ORIGIN)).toBe(DEFAULT_AFTER_LOGIN);
  });
});

describe("loginPathFor", () => {
  it("keeps path, query and fragment, encoded", () => {
    const path = loginPathFor({ pathname: "/applications/3", search: "?tab=letter", hash: "#top" });
    expect(path).toBe("/login?next=%2Fapplications%2F3%3Ftab%3Dletter%23top");
    const next = new URL(path, ORIGIN).searchParams.get("next");
    expect(safeNext(next, ORIGIN)).toBe("/applications/3?tab=letter#top");
  });

  it("never points back to the login page", () => {
    expect(loginPathFor({ pathname: "/login", search: "?next=/x", hash: "" })).toBe("/login");
    expect(loginPathFor({ pathname: "/", search: "", hash: "" })).toBe("/login");
  });
});
