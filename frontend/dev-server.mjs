// 개발용 서버: 정적 파일 제공 + /api 를 백엔드로 프록시 (같은 도메인처럼 동작 → CORS 설정 불필요, 쿠키 정상 동작)
// 사용법: node dev-server.mjs            (프론트 http://localhost:5173, 백엔드 http://localhost:8000)
//         BACKEND=http://localhost:8000 PORT=5173 node dev-server.mjs
import { createServer, request as httpRequest } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(fileURLToPath(new URL(".", import.meta.url)));
const PORT = Number(process.env.PORT || 5173);
const BACKEND = new URL(process.env.BACKEND || "http://localhost:8000");

const TYPES = {
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
  ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon", ".woff2": "font/woff2",
};

function proxy(req, res) {
  const upstream = httpRequest(
    { hostname: BACKEND.hostname, port: BACKEND.port, path: req.url, method: req.method, headers: { ...req.headers, host: BACKEND.host } },
    (up) => { res.writeHead(up.statusCode || 502, up.headers); up.pipe(res); },
  );
  upstream.on("error", () => {
    res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ detail: `백엔드(${BACKEND.origin})에 연결할 수 없어요. 서버가 켜져 있는지 확인해 주세요.` }));
  });
  req.pipe(upstream);
}

async function serveStatic(req, res) {
  let urlPath;
  try { urlPath = decodeURIComponent(new URL(req.url, "http://x").pathname); }
  catch { res.writeHead(400).end("Bad Request"); return; } // 잘못된 % 인코딩
  let file = normalize(join(ROOT, urlPath));
  // ROOT 자체이거나 ROOT 아래 경로만 허용 (frontend-secret 같은 이웃 폴더 차단)
  if (file !== ROOT && !file.startsWith(ROOT + sep)) { res.writeHead(403).end("Forbidden"); return; }
  try {
    if ((await stat(file)).isDirectory()) file = join(file, "index.html");
    const body = await readFile(file);
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] || "application/octet-stream", "Cache-Control": "no-cache" });
    res.end(body);
  } catch {
    res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }).end("Not Found");
  }
}

createServer((req, res) => {
  if (req.url.startsWith("/api/")) proxy(req, res);
  else serveStatic(req, res).catch(() => { if (!res.headersSent) res.writeHead(500); res.end(); });
}).listen(PORT, () => console.log(`프론트  http://localhost:${PORT}\n프록시  /api → ${BACKEND.origin}`));
