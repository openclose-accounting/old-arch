import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        // 127.0.0.1, not "localhost" — this rewrite is proxied server-side
        // by Next, and Node's fetch resolves "localhost" to ::1 first on
        // this machine, colliding with an unrelated IPv6-wildcard listener
        // on port 8000.
        destination: "http://127.0.0.1:8000/:path*",
      },
    ];
  },
};

export default nextConfig;
