/** Proxy /api/* to the FastAPI backend so session cookies stay same-origin. */
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";
module.exports = {
  experimental: {
    // Allow photo uploads through the /api rewrite proxy (default is 10MB and 30s).
    // Matches the 300MB cap in deploy/Caddyfile so up to 100MB photos (plus multipart overhead) pass through intact.
    proxyClientMaxBodySize: "300mb",
    proxyTimeout: 300000,
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
};
