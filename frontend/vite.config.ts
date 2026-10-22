import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const proxyTarget = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8005";
const proxy = {
  "/api": {
    target: proxyTarget,
    changeOrigin: true,
  },
};

// Tailscale Serve publica el frontend en un hostname *.ts.net. Vite bloquea
// por defecto cualquier host que no sea localhost, así que lo permitimos
// explícitamente (tanto el hostname actual como cualquier subdominio .ts.net).
const allowedHosts = ["tk-clip.tail2deee7.ts.net", ".ts.net"];

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    strictPort: true,
    proxy,
    allowedHosts,
  },
  preview: {
    host: "0.0.0.0",
    port: 5173,
    proxy,
    allowedHosts,
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
});
