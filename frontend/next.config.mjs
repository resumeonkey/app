/** @type {import('next').NextConfig} */
const nextConfig = {
  ...(process.env.RESUMONKEY_STATIC_BUILD === "1" && {
    output: "export",
    trailingSlash: true,
  }),
  images: { unoptimized: true },
};
export default nextConfig;
