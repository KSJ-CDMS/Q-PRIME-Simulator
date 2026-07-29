// The assistant is reached through the Q-PRIME gateway at
// http://localhost:8080/assistant/, so it is built under that base path and
// every asset/API URL resolves correctly behind the proxy. Port 3000 keeps
// working directly: "/" redirects to the base path.
const basePath = process.env.NEXT_PUBLIC_BASE_PATH || "";

/** @type {import('next').NextConfig} */
const nextConfig = {
    devIndicators: false,
    basePath: basePath || undefined,
    async redirects() {
        return basePath
            ? [
                  {
                      source: "/",
                      destination: basePath,
                      basePath: false,
                      permanent: false,
                  },
              ]
            : [];
    },
};

export default nextConfig;
