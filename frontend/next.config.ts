import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Keep the dev overlay out of the bottom-left corner of the sidebar.
  devIndicators: false,
  // Hosts used by the Freebuff preview proxy in front of the local dev server.
  allowedDevOrigins: [
    "pv-22e29aa0bfcd-agent37-99ffba81-df6e-47dc-ab62-30de6cc2369a.freebuff.site",
    "7pmaytjkyq-3000.agent37.app",
    "4w2fkve15p-3000.agent37.app",
    "pv-22e29aa0bfcd-agent37-2e532d72-b1bc-468a-9697-32f3e12b17ca.freebuff.site",
    "*.freebuff.site",
    "*.agent37.app",
  ],
  experimental: {
    // The preview proxy changes the Origin header, so allow it for Server Actions.
    serverActions: {
      allowedOrigins: [
        "localhost:3000",
        "127.0.0.1:3000",
        "*.freebuff.site",
        "*.agent37.app",
      ],
    },
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
