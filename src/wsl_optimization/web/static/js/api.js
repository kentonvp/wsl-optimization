function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function handle(response) {
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || body.detail || response.statusText);
  return body;
}

export async function getJSON(path, params = {}) {
  return handle(await fetch(path + query(params)));
}

export async function postJSON(path, body) {
  return handle(
    await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  );
}

/** Open a server-sent event stream and hand each parsed message to `onEvent`; resolves when the stream ends. */
export function stream(path, params, onEvent) {
  return new Promise((resolve, reject) => {
    const source = new EventSource(path + query(params));
    source.onmessage = (message) => {
      const event = JSON.parse(message.data);
      if (event.type === "error") {
        source.close();
        reject(new Error(event.message));
        return;
      }
      onEvent(event);
      if (event.type === "done") {
        source.close();
        resolve();
      }
    };
    source.onerror = () => {
      source.close();
      reject(new Error("The connection to the server closed early."));
    };
  });
}
