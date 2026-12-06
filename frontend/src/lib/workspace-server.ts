import { cookies } from "next/headers";

import { USE_MOCK_API, WORKSPACE_COOKIE } from "@/lib/api";

export async function workspaceRequest(): Promise<RequestInit | undefined> {
  if (USE_MOCK_API) return undefined;
  const token = (await cookies()).get(WORKSPACE_COOKIE)?.value;
  if (token && /^[A-Za-z0-9_-]{43}$/.test(token)) {
    return { headers: { Cookie: WORKSPACE_COOKIE + "=" + token } };
  }
}
