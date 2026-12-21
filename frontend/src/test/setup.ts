// Vitest setup. jest-dom matchers are registered for every test file;
// they are only used by the component tests (jsdom environment).
import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// findBy*/waitFor wait up to 3 s (default 1 s): on a busy machine or a
// shared CI runner a save -> request -> reload cycle can exceed 1 s.
// This changes how long a test waits, never what it asserts.
configure({ asyncUtilTimeout: 3000 });
