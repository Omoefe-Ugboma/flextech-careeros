// Where to go after signing in, from the login page's `next` parameter.
//
// `next` is accepted only if, parsed against the application's own
// origin, it resolves to exactly that origin. The returned value is never
// the raw string: only the parsed path, query string and fragment, so
// navigation always stays inside the app. Anything doubtful falls back.

export const DEFAULT_AFTER_LOGIN = "/dashboard";

const MAX_DECODING_LAYERS = 3;
// A backslash or any control character (including tab and newline).
// eslint-disable-next-line no-control-regex
const UNSAFE_CHARACTERS = /[\\\u0000-\u001F\u007F]/;
const SCHEME = /^[a-z][a-z0-9+.-]*:/i;

export function safeNext(
  raw: string | null | undefined,
  appOrigin: string = window.location.origin,
): string {
  const fallback = DEFAULT_AFTER_LOGIN;
  if (!raw) return fallback;

  // Check the raw value and every decoding layer, so encoded variants
  // (%5C, %2F%2F, %09, double encoding) can't smuggle anything in.
  let layer = raw;
  for (let depth = 0; ; depth++) {
    const trimmed = layer.trimStart();
    if (UNSAFE_CHARACTERS.test(layer)) return fallback;
    if (trimmed.startsWith("//")) return fallback; // protocol-relative
    if (depth > 0 && SCHEME.test(trimmed)) return fallback; // encoded scheme

    let decoded: string;
    try {
      decoded = decodeURIComponent(layer);
    } catch {
      return fallback; // malformed encoding
    }
    if (decoded === layer) break;
    if (depth === MAX_DECODING_LAYERS) return fallback;
    layer = decoded;
  }

  let url: URL;
  try {
    url = new URL(raw, appOrigin + "/");
  } catch {
    return fallback;
  }
  if (url.origin !== appOrigin) return fallback; // exact origin only
  if (url.pathname.startsWith("//")) return fallback;
  if (url.pathname === "/login") return fallback; // no redirect loop
  return url.pathname + url.search + url.hash;
}

// The login URL that brings the user back to `location` afterwards.
export function loginPathFor(location: {
  pathname: string;
  search: string;
  hash: string;
}): string {
  const current = location.pathname + location.search + location.hash;
  if (!current || current === "/" || location.pathname === "/login") return "/login";
  return `/login?next=${encodeURIComponent(current)}`;
}
