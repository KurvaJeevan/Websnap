/** Proxy /api/* to the FastAPI backend(s) so session cookies stay same-origin.
 *  Set GUEST_BACKEND_URL to a dedicated `app.guest_main:app` server so guest gallery
 *  viewing & downloading are completely isolated from photographer uploads/processing. */
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";
const GUEST_BACKEND = process.env.GUEST_BACKEND_URL || BACKEND;
module.exports = {
  experimental: {
    // Allow photo uploads through the /api rewrite proxy (default is 10MB and 30s).
    // Matches the 300MB cap in deploy/Caddyfile so up to 100MB photos (plus multipart overhead) pass through intact.
    proxyClientMaxBodySize: "300mb",
    proxyTimeout: 300000,
  },
  async rewrites() {
    return [
      { source: "/api/guest/:path*", destination: `${GUEST_BACKEND}/api/guest/:path*` },
      { source: "/api/:path*", destination: `${BACKEND}/api/:path*` },
    ];
  },
};
