// Tiny static server that behaves like GitHub Pages: files live under a base
// path, and anything missing gets 404.html with status 404.
import { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import path from 'node:path';

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8',
  '.xml': 'application/xml; charset=utf-8',
};

export async function serve(dir, basePath = '/', port = 0) {
  const root = path.resolve(dir);
  const server = createServer(async (request, response) => {
    let pathname = null;
    try { ({ pathname } = new URL(request.url, 'http://localhost')); } catch { /* unparseable target: treated as not found */ }
    const send = (status, body, type) => {
      response.writeHead(status, { 'content-type': type, 'cache-control': 'no-store' });
      response.end(request.method === 'HEAD' ? undefined : body);
    };
    let file = null;
    let relative = null;
    if (pathname?.startsWith(basePath)) {
      try { relative = decodeURIComponent(pathname.slice(basePath.length)); } catch { /* malformed escape: not found */ }
    }
    if (relative !== null) {
      const candidate = path.join(root, relative);
      if (candidate === root || candidate.startsWith(root + path.sep)) {
        const info = await stat(candidate).catch(() => null);
        if (info?.isFile()) file = candidate;
        else if (info?.isDirectory() && pathname.endsWith('/')) file = path.join(candidate, 'index.html');
      }
    }
    try {
      if (file === null) throw new Error('not found');
      send(200, await readFile(file), TYPES[path.extname(file)] ?? 'application/octet-stream');
    } catch {
      const fallback = await readFile(path.join(root, '404.html')).catch(() => 'Not found');
      send(404, fallback, TYPES['.html']);
    }
  });
  await new Promise((resolve) => server.listen(port, '127.0.0.1', resolve));
  return {
    url: `http://127.0.0.1:${server.address().port}${basePath}`,
    close: () => new Promise((resolve) => server.close(resolve)),
  };
}
