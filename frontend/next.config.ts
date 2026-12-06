import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: process.env.PUSULA_STANDALONE === "1" ? "standalone" : undefined,
  redirects() {
    return ["/", "/industrial"].map((source) => ({
      source, destination: "/industrial/briefing", permanent: false,
    }));
  },
  cacheComponents: true,
  partialPrefetching: true,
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
