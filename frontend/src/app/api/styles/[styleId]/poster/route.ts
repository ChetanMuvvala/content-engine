import { NextResponse } from "next/server";
import { getBackendUrl } from "@/lib/api/server";
import { getSessionContext } from "@/lib/auth";

export const dynamic = "force-dynamic";

const styleIdPattern = /^[a-z0-9-]+$/;

export async function GET(
  request: Request,
  context: { params: Promise<{ styleId: string }> },
) {
  void request;
  const { styleId } = await context.params;
  if (!styleIdPattern.test(styleId)) {
    return NextResponse.json({ error: "not_found" }, { status: 404 });
  }
  const session = await getSessionContext();
  if (!session?.accessToken) {
    return NextResponse.json({ error: "unauthenticated" }, { status: 401 });
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${getBackendUrl()}/api/v1/styles/${styleId}/poster`, {
      headers: { Authorization: `Bearer ${session.accessToken}` },
      cache: "no-store",
      redirect: "follow",
    });
  } catch {
    return NextResponse.json({ error: "backend_unreachable" }, { status: 502 });
  }
  if (!upstream.ok || !upstream.body) {
    return NextResponse.json(
      { error: upstream.status === 404 ? "not_found" : "poster_unavailable" },
      { status: upstream.status === 404 ? 404 : 502 },
    );
  }
  return new NextResponse(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "image/jpeg",
      "Cache-Control": "private, max-age=3600",
    },
  });
}
