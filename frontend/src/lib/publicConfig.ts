// Deployment configuration from the backend (GET /api/v1/config).
// The backend alone decides whether real candidate data may be processed
// (backend/app/core/release_controls.py). This module never assumes
// "live": until the backend says so, the app behaves as a demo.
import { useEffect, useState } from "react";

import api from "./api";

export interface DemoPersona {
  id: string;
  name: string;
  title: string;
  description: string;
}

export interface PublicConfig {
  data_mode: "demo" | "live";
  cv_upload_acknowledgement: string;
  privacy_notice: { url: string; version: string } | null;
  // "invited": only an invited address can register. Missing: open.
  registration?: "open" | "invited";
  // Whether candidates can send applications to employers here. Missing: no.
  employer_applications?: boolean;
  // Who a visitor can explore the demo as. Missing or empty: switched off.
  demo_personas?: DemoPersona[];
}

export type PublicConfigState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "loaded"; config: PublicConfig };

let cached: Promise<PublicConfig> | null = null;

function isConfig(value: unknown): value is PublicConfig {
  const data = value as Partial<PublicConfig> | null;
  return (
    !!data &&
    (data.data_mode === "demo" || data.data_mode === "live") &&
    typeof data.cv_upload_acknowledgement === "string" &&
    (data.privacy_notice === null ||
      (typeof data.privacy_notice?.url === "string" &&
        typeof data.privacy_notice?.version === "string"))
  );
}

export function loadPublicConfig(): Promise<PublicConfig> {
  cached ??= api.get<unknown>("/api/v1/config").then((response) => {
    if (!isConfig(response.data)) throw new Error("Unexpected configuration.");
    return response.data;
  });
  // A failed load is not cached: the next caller tries again.
  cached.catch(() => {
    cached = null;
  });
  return cached;
}

export function resetPublicConfigForTests(): void {
  cached = null;
}

export function usePublicConfig(): PublicConfigState {
  const [state, setState] = useState<PublicConfigState>({ status: "loading" });
  useEffect(() => {
    let active = true;
    loadPublicConfig().then(
      (config) => active && setState({ status: "loaded", config }),
      () => active && setState({ status: "error" }),
    );
    return () => {
      active = false;
    };
  }, []);
  return state;
}

export function employerApplicationsOn(state: PublicConfigState): boolean {
  return state.status === "loaded" && state.config.employer_applications === true;
}

// True when real candidate data may be uploaded: only when the backend
// reports "live". A build flag can add the demo banner but never remove it.
export function isLiveMode(state: PublicConfigState): boolean {
  return state.status === "loaded" && state.config.data_mode === "live";
}

export function showDemoBanner(state: PublicConfigState, buildDemoFlag: string | undefined): boolean {
  return buildDemoFlag === "true" || !isLiveMode(state);
}
