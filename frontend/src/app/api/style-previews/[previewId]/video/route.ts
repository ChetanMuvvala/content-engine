import { NextResponse, type NextRequest } from "next/server";
import { getBackendUrl } from "@/lib/api/server";
import { getSessionContext } from "@/lib/auth";

export const dynamic = "force-dynamic";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ previewId: string }> },
) {
  const { previewId } = await context.params;
  if (!uuidPattern.test(previewId)) {
    return NextResponse.json({ error: "not_found" }, { status: 404 });
  }
  const session = await getSessionContext();
  if (!session?.accessToken) {
    return NextResponse.json({ error: "unauthenticated" }, { status: 401 });
  }

  const headers: Record<string, string> = {
    Authorization: `Bearer ${session.accessToken}`,
  };
  const range = request.headers.get("range");
  if (range) headers.Range = range;

  let upstream: Response;
  try {
    upstream = await fetch(
      `${getBackendUrl()}/api/v1/style-previews/${previewId}/video`,
      {
        headers,
        cache: "no-store",
        redirect: "follow",
      },
    );
  } catch {
    return NextResponse.json({ error: "backend_unreachable" }, { status: 502 });
  }
  if (!upstream.ok && upstream.status !== 206) {
    return NextResponse.json(
      {
        error:
          upstream.status === 404 ? "not_found" : "preview_unavailable",
      },
      { status: upstream.status === 404 ? 404 : 502 },
    );
  }
  if (!upstream.body) {
    return NextResponse.json({ error: "preview_unavailable" }, { status: 502 });
  }

  const responseHeaders = new Headers();
  responseHeaders.set(
    "Content-Type",
    upstream.headers.get("content-type") ?? "video/mp4",
  );
  responseHeaders.set("Cache-Control", "private, max-age=300");
  responseHeaders.set(
    "Accept-Ranges",
    upstream.headers.get("accept-ranges") ?? "bytes",
  );
  for (const name of ["content-length", "content-range"]) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }

  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}
