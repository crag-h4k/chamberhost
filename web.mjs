import {readFileSync} from 'node:fs';

const origin = 'http://127.0.0.1:3001';
const headers = {Origin: origin, 'Content-Type': 'application/json'};
async function request(path, data) {
  const response = await fetch(origin + path, {
    method: data ? 'POST' : 'GET', headers, redirect: 'error',
    body: JSON.stringify(data), signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response;
}

const password = readFileSync('/run/chamber/ui-password', 'utf8').trim();
const login = await request('/auth/session', {password});
headers.Cookie = login.headers.getSetCookie().map(value => value.split(';', 1)[0]).join('; ');
const operation = process.argv[2];
let response;
if (operation === 'client') {
  response = await request('/api/client-auth/clients', {
    label: 'chamberhost LAN proxy', clientKind: 'desktop-local', dedupeKey: 'chamberhost-authentik',
  });
} else if (operation === 'quota') {
  response = await request('/api/quota/accounts/usage?providers=codex,claude');
} else {
  throw new Error('Unknown operation');
}
process.stdout.write(JSON.stringify(await response.json()));
