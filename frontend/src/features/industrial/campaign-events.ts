import { url } from "./api";

/** Coalesce persisted events arriving during a read. Reconnection replays from the last committed cursor. */
export function subscribeCampaign(
  path: string,
  cursor: number,
  base: string | undefined,
  load: (signal: AbortSignal) => Promise<void>,
  onError: (reason: unknown) => void,
  blocked?: () => boolean,
) {
  const controller = new AbortController();
  const stream = new EventSource(url(path + "/events?after=" + cursor, base), { withCredentials: true });
  let dirty = false,
    pending = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  async function flush() {
    if (controller.signal.aborted || pending || !dirty) return;
    if (blocked?.()) {
      if (timer === undefined)
        timer = setTimeout(() => {
          timer = undefined;
          void flush();
        }, 100);
      return;
    }
    pending = true;
    dirty = false;
    try {
      await load(controller.signal);
      if (blocked?.()) dirty = true;
    } catch (reason) {
      if (!controller.signal.aborted) onError(reason);
    } finally {
      pending = false;
      if (dirty) void flush();
    }
  }
  stream.addEventListener("campaign.event", () => {
    dirty = true;
    void flush();
  });
  return () => {
    controller.abort();
    stream.close();
    clearTimeout(timer);
  };
}
