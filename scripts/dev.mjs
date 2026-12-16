import { spawn } from "node:child_process";

const npm = process.platform === "win32" ? "npm.cmd" : "npm";
const children = [];

function start(command, args, label) {
  const child = spawn(command, args, { stdio: "inherit", cwd: process.cwd(), shell: process.platform === "win32" });
  children.push(child);
  child.on("error", (error) => console.error(`[${label}] ${error.message}`));
  child.on("exit", (code, signal) => {
    if (code && code !== 0) console.error(`[${label}] exited with code ${code}`);
    if (signal) console.error(`[${label}] stopped by ${signal}`);
  });
  return child;
}

start("python", ["-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8005"], "backend");
start(npm, ["run", "dev:frontend"], "frontend");

function shutdown() {
  for (const child of children) {
    if (!child.killed) child.kill();
  }
}

process.on("SIGINT", () => { shutdown(); process.exit(0); });
process.on("SIGTERM", () => { shutdown(); process.exit(0); });
process.on("exit", shutdown);
