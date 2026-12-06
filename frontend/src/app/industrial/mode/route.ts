import { cookies } from "next/headers";
import { workspaceModeCookie } from "@/features/industrial/workspace-mode";

export async function POST(request: Request) {
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin" && site !== "none") {
    return new Response(null, { status: 403 });
  }
  const mode = new URL(request.url).searchParams.get("view");
  if (mode !== "live" && mode !== "demo") {
    return new Response(null, { status: 400 });
  }
  (await cookies()).set(workspaceModeCookie, mode, {
    httpOnly: true,
    secure: process.env.INDUSTRIAL_DATA_MODE === "live",
    path: "/",
    sameSite: "lax",
  });
  return new Response(null, {
    status: 303,
    headers: { Location: "/industrial/briefing", "Cache-Control": "no-store" },
  });
}
