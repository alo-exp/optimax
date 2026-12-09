import assert from 'node:assert/strict';
import { request } from 'node:http';
import { mkdtemp, mkdir, writeFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { serve } from '../e2e/server.mjs';

// Raw request so the path reaches the server exactly as written (fetch would normalise it).
const get = (base, rawPath) => new Promise((resolve, reject) => {
  const url = new URL(base);
  request({ host: url.hostname, port: url.port, path: rawPath, method: 'GET', timeout: 2000 }, (res) => {
    let body = '';
    res.setEncoding('utf8');
    res.on('data', (chunk) => { body += chunk; });
    res.on('end', () => resolve({ status: res.statusCode, body }));
  }).on('timeout', function () { this.destroy(new Error('request timed out')); }).on('error', reject).end();
});

async function withServer(fn) {
  const tmp = await mkdtemp(path.join(os.tmpdir(), 'optimax-server-test-'));
  const dist = path.join(tmp, 'dist');
  await mkdir(path.join(dist, 'docs'), { recursive: true });
  await writeFile(path.join(dist, 'index.html'), 'HOME');
  await writeFile(path.join(dist, '404.html'), 'NOTFOUND');
  await writeFile(path.join(tmp, 'secret.txt'), 'SECRET');
  const server = await serve(dist, '/optimax/');
  try { await fn(server.url); } finally { await server.close(); await rm(tmp, { recursive: true, force: true }); }
}

const bad = {
  'malformed percent escape': '/optimax/%E0',
  'NUL byte': '/optimax/%00',
  'encoded traversal': '/optimax/%2e%2e/secret.txt',
  'double-dot traversal': '/optimax/../secret.txt',
  'encoded slash traversal': '/optimax/..%2fsecret.txt',
  'directory without slash': '/optimax/docs',
  'directory with slash, no index': '/optimax/docs/',
  'over-long path': `/optimax/${'a'.repeat(5000)}`,
  'outside base path': '/elsewhere',
  'scheme-less double slash': '//',
  'absolute-form target': 'http://[',
};

for (const [name, rawPath] of Object.entries(bad)) {
  test(`server answers 404 and keeps serving: ${name}`, { timeout: 5000 }, async () => {
    await withServer(async (base) => {
      const res = await get(base, rawPath);
      assert.equal(res.status, 404);
      assert.ok(!res.body.includes('SECRET'));
      const next = await get(base, '/optimax/');
      assert.equal(next.status, 200);
      assert.equal(next.body, 'HOME');
    });
  });
}
