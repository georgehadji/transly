/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@transly/ui", "@transly/shared"],
  output: "export",
  distDir: "dist",
};

export default nextConfig;
