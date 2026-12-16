import { NextResponse, type NextRequest } from "next/server";
import { getBackendUrl } from "@/lib/api/server";
import { getSessionContext } from "@/lib/auth";

export const dynamic = "force-dynamic";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  if (!uuidPattern.test(id)) {
    return NextResponse.json({ error: "not_found" }, { status: 404 });
  }
  const session = await getSessionContext();
  if (!session?.accessToken) {
    return NextResponse.json({ error: "unauthenticated" }, { status: 401 });
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${getBackendUrl()}/api/v1/brand-assets/${id}/file`, {
      headers: { Authorization: `Bearer ${session.accessToken}` },
      cache: "no-store",
      redirect: "follow",
    });
  } catch {
    return NextResponse.json({ error: "backend_unreachable" }, { status: 502 });
  }
  if (!upstream.ok || !upstream.body) {
    return NextResponse.json(
      { error: upstream.status === 404 ? "not_found" : "asset_unavailable" },
      { status: upstream.status === 404 ? 404 : 502 },
    );
  }
  return new NextResponse(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/octet-stream",
      "Cache-Control": "private, max-age=120",
    },
  });
}
