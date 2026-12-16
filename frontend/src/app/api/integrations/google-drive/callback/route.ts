import { NextResponse, type NextRequest } from "next/server";
import { getBackendUrl } from "@/lib/api/server";

export const dynamic = "force-dynamic";

/**
 * Public OAuth callback for Google Drive.
 *
 * Google redirects the browser to the frontend origin, which is the only public
 * URL in this setup. This route forwards the code and state to the backend,
 * then sends the browser back to the Footage page on the same origin.
 */
export async function GET(request: NextRequest) {
  const incoming = new URL(request.url);
  const backendUrl = new URL(
    `${getBackendUrl()}/api/v1/integrations/google-drive/callback`,
  );
  incoming.searchParams.forEach((value, key) => {
    backendUrl.searchParams.set(key, value);
  });

  let upstream: Response;
  try {
    upstream = await fetch(backendUrl, { redirect: "manual", cache: "no-store" });
  } catch {
    return new NextResponse(null, {
      status: 302,
      headers: { Location: "/footage?drive=error", "Cache-Control": "no-store" },
    });
  }

  const location = upstream.headers.get("location");
  let locationPath = "/footage?drive=error";
  if (location) {
    try {
      const redirect = new URL(location, "http://callback.invalid");
      locationPath = `${redirect.pathname}${redirect.search}`;
    } catch {
      // Keep the error redirect below.
    }
  }
  // Use a relative Location header. The proxy hides the public origin
  // (request.url may point at localhost), so the browser resolves this path
  // against the preview URL it is already on.
  return new NextResponse(null, {
    status: 302,
    headers: { Location: locationPath, "Cache-Control": "no-store" },
  });
}
