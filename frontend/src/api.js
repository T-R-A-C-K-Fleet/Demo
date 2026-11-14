// POST helper for the Python server. Throws Error(message) so the UI can show it.
export async function api(path, body, method = "POST") {
  const opts = { method, headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch("/api" + path, opts);
  } catch {
    throw new Error("Can't reach the server. Is it running on port 8000?");
  }

  if (!res.ok) {
    let message = res.statusText;
    try {
      const j = await res.json();
      message = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* keep statusText */
    }
    throw new Error(message);
  }
  return res.json().catch(() => ({}));
}
