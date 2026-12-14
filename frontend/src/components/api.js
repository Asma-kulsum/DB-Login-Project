const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
let sessionExpiredHandler = null;

export function setSessionExpiredHandler(handler) {
  sessionExpiredHandler = handler;
}

async function requestJson(path, { method = "GET", body, token } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error(
      "Could not connect to the server. Check that the backend is running.",
    );
  }

  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && token) {
    sessionExpiredHandler?.();
    throw new Error("Session expired. Please sign in again.");
  }
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join(" ")
      : data.detail;
    throw new Error(detail || "The request could not be completed.");
  }
  return data;
}

export function postJson(path, body) {
  return requestJson(path, { method: "POST", body });
}

export function getAuthorizedJson(path, token) {
  return requestJson(path, { token });
}

export function postAuthorizedJson(path, token, body) {
  return requestJson(path, { method: "POST", token, body });
}
