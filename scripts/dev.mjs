import { spawn, spawnSync } from "node:child_process";
import { networkInterfaces } from "node:os";
import { fileURLToPath } from "node:url";

const children = [];
let stopping = false;
const project = fileURLToPath(new URL("../", import.meta.url));

function start(command, args, label) {
  const child = spawn(command, args, { stdio: "inherit", cwd: project, windowsHide: true });
  children.push(child);
  child.on("error", (error) => {
    console.error(`[${label}] ${error.message}`);
    shutdown();
    process.exitCode = 1;
  });
  child.on("exit", (code, signal) => {
    if (code && code !== 0) console.error(`[${label}] exited with code ${code}`);
    if (signal) console.error(`[${label}] stopped by ${signal}`);
    if (!stopping) {
      shutdown();
      process.exitCode = code || (signal ? 1 : 0);
    }
  });
  return child;
}

console.log("Starting frontend and backend with LAN access. Device server port: 8005.");
for (const addresses of Object.values(networkInterfaces())) {
  for (const address of addresses || []) {
    if (address.family === "IPv4" && !address.internal) {
      if (address.address.startsWith("169.254.")) {
        console.warn(`Network warning: ${address.address} is a self-assigned address. Reconnect this adapter to obtain an IPv4 address; VPS database access may be unavailable.`);
      } else {
        console.log(`Device server IP: ${address.address} (use the adapter on the devices' network)`);
      }
    }
  }
}
start("python", ["-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8005"], "backend");
start(process.execPath, [fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)), "--host", "0.0.0.0", "--port", "5173", "--strictPort"], "frontend");

function shutdown() {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      if (process.platform === "win32") {
        spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
      } else {
        child.kill("SIGTERM");
      }
    }
  }
}

process.on("SIGINT", () => { shutdown(); process.exit(0); });
process.on("SIGTERM", () => { shutdown(); process.exit(0); });
process.on("exit", shutdown);
