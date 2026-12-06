import type { NextConfig } from "next";

// NEXT_PUBLIC_STATIC_SNAPSHOTS=1 builds the static site for GitHub Pages
// (no backend: valuations come from precomputed snapshots, see lib/api.ts).
// NEXT_PUBLIC_BASE_PATH is the repository path Pages serves it under.
const isStatic = process.env.NEXT_PUBLIC_STATIC_SNAPSHOTS === "1";
const basePath = process.env.NEXT_PUBLIC_BASE_PATH || undefined;

const nextConfig: NextConfig = isStatic
  ? { output: "export", basePath, trailingSlash: true, images: { unoptimized: true } }
  : {};

export default nextConfig;
