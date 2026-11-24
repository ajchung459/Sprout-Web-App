
import { defineConfig } from "vite"; // Imports Vite's configuration helper.
import react from "@vitejs/plugin-react"; // Enables React support in Vite.

export default defineConfig({

  // Proxy forwards requests from the React development server to the Python FastAPI backend running on port 8000.

  // This allows React to use relative URLs such as /status // instead of specifying http://127.0.0.1:8000/status.
  plugins: [react()], // Enables React's development features.
  server: {
    proxy: {
      "/mode": "http://127.0.0.1:8000",
      "/status": "http://127.0.0.1:8000",
      "/logs": "http://127.0.0.1:8000",
      "/video": "http://127.0.0.1:8000",
      "/presets": "http://127.0.0.1:8000",
      "/gestures": "http://127.0.0.1:8000",
      "/preview": "http://127.0.0.1:8000",
      "/stop": "http://127.0.0.1:8000"
    }
  }
});
