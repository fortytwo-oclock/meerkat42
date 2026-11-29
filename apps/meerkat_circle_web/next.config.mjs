/** @type {import('next').NextConfig} */
const hubUrl = (process.env.HUB_URL || "https://app.openmeerkat.com").replace(/\/+$/, "");

const nextConfig = {
  output: "standalone",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${hubUrl}/api/:path*`,
      },
      {
        source: "/ws/:path*",
        destination: `${hubUrl}/ws/:path*`,
      },
    ];
  },
};

export default nextConfig;
